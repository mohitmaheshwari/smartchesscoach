"""Deterministic facts about a position, computed before the move is known.

Mohit's ruling of 2026-11-30, section 8: "Implement the deterministic
primitives immediately", and "For every primitive, maintain its semantic
definition, exclusions, required inputs, output contract, uncertainty
handling, independent validation and consuming canonical detector IDs."
Each primitive here carries that record in `SPECS`.

NO OUTCOME LEAKAGE, STRUCTURALLY (section 3)
--------------------------------------------
Every function in this module takes a board, and at most a move under
consideration. None of them can see the move actually played, its cp_loss,
the next position or the game result, because none of those is a parameter.
That is deliberate: `is_critical` became useless as a pre-move slice
precisely because it was assigned downstream of cp_loss
(analysis_interpreter.py:440; 100% of >=100cp errors are marked critical,
measured on 2,168 decisions). A signature that cannot accept the outcome
cannot leak it, and tests/test_position_primitives.py asserts it.

WHAT IS AND IS NOT HERE
-----------------------
These are the primitives that are a direct read of the position. The
research primitives -- pre-move difficulty, and the judgement-bearing
dimensions of move activity -- are NOT here and must not be faked with a
cheap proxy, which is how `is_critical` got misused in the first place.

Section 7 asks that move activity be separated into dimensions rather than
collapsed to an active/passive flag. Three of those dimensions are a
deterministic count and so belong in this module: own mobility, threat
creation, and restriction of the opponent. The others -- initiative,
prophylaxis, defensive contribution, counterplay, piece improvement --
require a definition before they require code, and are deliberately absent.

Activity is kept independent of soundness, as section 7 requires: nothing
here consults an engine, so an active move can be bad and a defensive move
can be active.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple

import chess

# Standard values. The king is excluded from material: it is never captured,
# and including it makes every balance identical.
PIECE_CP = {
    chess.PAWN: 100,
    chess.KNIGHT: 300,
    chess.BISHOP: 320,
    chess.ROOK: 500,
    chess.QUEEN: 900,
}


@dataclass(frozen=True)
class PrimitiveSpec:
    """The record section 8 requires for every primitive."""
    name: str
    definition: str
    exclusions: str
    inputs: str
    output: str
    uncertainty: str
    validation: str
    consumers: Tuple[str, ...]


SPECS: Dict[str, PrimitiveSpec] = {}


def _spec(**kw) -> None:
    SPECS[kw["name"]] = PrimitiveSpec(**kw)


# --------------------------------------------------------------- material --

_spec(
    name="material_balance",
    definition="Centipawn material the side to move holds minus the "
               "opponent's, counting pawn 100, knight 300, bishop 320, "
               "rook 500, queen 900.",
    exclusions="The king is not counted. No positional term, no "
               "compensation, no engine evaluation. Being materially up is "
               "not the same as standing better and this primitive does "
               "not claim otherwise.",
    inputs="The position before the move. Nothing else.",
    output="int, player-relative centipawns. Positive means the side to "
           "move holds more material.",
    uncertainty="None; it is a count. The judgement about what a material "
                "lead is worth belongs to whatever consumes it.",
    validation="Exact by construction. Controls: the start position is 0, "
               "and the value flips sign when the board is mirrored.",
    consumers=("CG-01-10", "CG-03-06"),
)


def material_balance(board: chess.Board) -> int:
    """Centipawn material for the side to move, minus the opponent's."""
    me = board.turn
    total = 0
    for piece_type, value in PIECE_CP.items():
        total += value * len(board.pieces(piece_type, me))
        total -= value * len(board.pieces(piece_type, not me))
    return total


# ----------------------------------------------------------------- queens --

_spec(
    name="queens_on_board",
    definition="How many queens remain, for each side.",
    exclusions="Says nothing about the phase. A queenless position is not "
               "automatically an endgame, which CG-21-18's MUST NOT FIRE "
               "clause states explicitly.",
    inputs="The position before the move.",
    output="(mine, theirs) counts, from the side to move's point of view. "
           "Promotion can make either exceed one.",
    uncertainty="None. It is a count of pieces on squares, so there "
                "is no estimate and nothing to be uncertain about.",
    validation="Exact by construction. Controls: one each at the start, zero on a bare-kings board, and promotion can take it above one.",
    consumers=("CG-21-18", "CG-06-09"),
)


def queens_on_board(board: chess.Board) -> Tuple[int, int]:
    me = board.turn
    return (len(board.pieces(chess.QUEEN, me)),
            len(board.pieces(chess.QUEEN, not me)))


# -------------------------------------------------------------- castling ---

_spec(
    name="castling_sides",
    definition="Which wing each king has castled to, derived from the move "
               "history: 'king', 'queen', or None when the king has not "
               "castled.",
    exclusions="A king that walked to g1 by hand has NOT castled. CG-21-19 "
               "requires both kings actually castled and on opposite wings, "
               "so a king merely sitting on the other side does not count.",
    inputs="The move history. A bare FEN cannot answer this and the "
           "function returns (None, None) for one.",
    output="(white_side, black_side).",
    uncertainty="Returns None rather than guessing when the history is "
                "absent or truncated.",
    validation="Exact where the history is present. The control is a king "
               "walked to g1 move by move, which must read None.",
    consumers=("CG-21-19",),
)


def castling_sides(board: chess.Board) -> Tuple[Optional[str], Optional[str]]:
    """(white, black) -> 'king' | 'queen' | None, from the move stack."""
    sides: Dict[chess.Color, Optional[str]] = {chess.WHITE: None,
                                               chess.BLACK: None}
    replay = chess.Board()
    try:
        moves = list(board.move_stack)
    except AttributeError:
        return (None, None)
    for move in moves:
        if replay.is_kingside_castling(move):
            sides[replay.turn] = "king"
        elif replay.is_queenside_castling(move):
            sides[replay.turn] = "queen"
        replay.push(move)
    return (sides[chess.WHITE], sides[chess.BLACK])


def castled_opposite_wings(board: chess.Board) -> bool:
    w, b = castling_sides(board)
    return bool(w and b and w != b)


# ------------------------------------------------------------- recapture ---

_spec(
    name="is_recapture",
    definition="The move captures on the square the opponent just captured "
               "on.",
    exclusions="A capture on any other square is not a recapture. Whether "
               "the recapture is correct is a separate question this "
               "primitive does not touch -- CG-02-05 fires only when a "
               "better in-between move existed, which needs an engine.",
    inputs="The position before the move, which must carry at least one "
           "ply of history, and the move under consideration.",
    output="bool. False when the history is missing, never None, because "
           "the absence of a previous capture genuinely means not a "
           "recapture.",
    uncertainty="None when the history is present. With no history "
                "the answer is False rather than unknown, because a "
                "move with nothing before it cannot be a recapture.",
    validation="Exact. Controls: a capture on a different square is False, "
               "and a first-move capture with no history is False.",
    consumers=("CG-02-05", "CG-02-03"),
)


def is_recapture(board: chess.Board, move: chess.Move) -> bool:
    if not board.is_capture(move):
        return False
    try:
        previous = board.peek()
    except (IndexError, AttributeError):
        return False
    # copy WITH the stack: copy(stack=False) drops the very history pop()
    # needs, which made this return False for every real recapture.
    before = board.copy()
    try:
        before.pop()
    except (IndexError, AttributeError):
        return False
    # `before` is now the position prior to the opponent's move.
    if not before.is_capture(previous):
        return False
    return previous.to_square == move.to_square


# ---------------------------------------------------- activity dimensions --
# Section 7: separate dimensions, never one active/passive flag, and kept
# independent of soundness. These three are a count; the judgement-bearing
# dimensions are deliberately not implemented.

_spec(
    name="own_mobility",
    definition="How many legal moves the side to move has.",
    exclusions="Not a measure of how good the position is, and NOT a "
               "difficulty measure -- CG-21-14's MUST NOT FIRE clause "
               "rejects 'many legal moves alone' as complexity.",
    inputs="The position before the move.",
    output="int, the number of legal moves available to the side to "
           "move in this position.",
    uncertainty="None as a count. Whether mobility means anything "
                "about activity is the open question, not the number.",
    validation="Exact. Control: 20 at the start position.",
    consumers=("CG-11-04",),
)


def own_mobility(board: chess.Board) -> int:
    return board.legal_moves.count()


_spec(
    name="threat_creation",
    definition="How much enemy material this move newly attacks: the "
               "centipawn value of enemy men attacked after the move that "
               "the same mover was not already attacking before it.",
    exclusions="Attacking something is not threatening it -- the target may "
               "be defended, and the attack may be unsound. Soundness is "
               "deliberately not consulted, so an unsound aggressive move "
               "scores high here, which section 7 requires.",
    inputs="The position before the move, and the move.",
    output="int centipawns newly attacked by the moved piece.",
    uncertainty="None as a count. Its usefulness as an 'activity' signal "
                "is the thing that needs validating, not the count itself.",
    validation="Controls: a quiet developing move scores 0 or near it; a "
               "move forking two pieces scores their combined value.",
    consumers=("CG-06-01", "CG-06-02", "CG-13-02"),
)


def threat_creation(board: chess.Board, move: chess.Move) -> int:
    me = board.turn
    them = not me
    before = set()
    for square in board.attacks(move.from_square):
        piece = board.piece_at(square)
        if piece is not None and piece.color == them:
            before.add(square)
    after_board = board.copy(stack=False)
    after_board.push(move)
    gained = 0
    for square in after_board.attacks(move.to_square):
        if square in before:
            continue
        piece = after_board.piece_at(square)
        if piece is not None and piece.color == them:
            gained += PIECE_CP.get(piece.piece_type, 0)
    return gained


_spec(
    name="restriction",
    definition="How many legal moves the move takes away from the "
               "opponent: their legal-move count before this move minus "
               "after it.",
    exclusions="Giving check collapses the opponent's options and will "
               "dominate this number, so a consumer must either exclude "
               "checks or treat them separately. Fewer options is not the "
               "same as a worse position.",
    inputs="The position before the move, and the move.",
    output="int, which may be negative when the move frees the opponent.",
    uncertainty="None as a count. Whether a drop in the opponent's "
                "options means he has been restricted, or merely checked, "
                "is the open question the consumer must settle.",
    validation="Controls: a move giving check scores high; a quiet move on "
               "the far wing scores near zero.",
    consumers=("CG-11-20", "CG-06-02"),
)


def restriction(board: chess.Board, move: chess.Move) -> int:
    probe = board.copy(stack=False)
    probe.turn = not board.turn
    try:
        before = probe.legal_moves.count()
    except (ValueError, AssertionError):
        return 0
    after_board = board.copy(stack=False)
    after_board.push(move)
    return before - after_board.legal_moves.count()


def activity_vector(board: chess.Board, move: chess.Move) -> Dict[str, int]:
    """The deterministic dimensions of activity, as separate numbers.

    Section 7 forbids collapsing these into one active/passive flag, so this
    returns the dimensions and never a verdict.
    """
    return {
        "own_mobility_before": own_mobility(board),
        "threat_creation": threat_creation(board, move),
        "restriction": restriction(board, move),
    }


# --------------------------------------------------------------- summary ---


def all_specs() -> List[PrimitiveSpec]:
    return [SPECS[k] for k in sorted(SPECS)]


def consumers_covered() -> List[str]:
    out = set()
    for spec in SPECS.values():
        out.update(spec.consumers)
    return sorted(out)
