"""What kind of move he chose, when he genuinely had a choice.

SIXTEEN DETECTORS, ONE QUESTION. Every row in the risk-taking and
playing-personality category reads the same way: "given several equally
good moves, he reliably picks the <X> one". Aggressive, defensive, sharp,
calm, trading, tension-keeping, simplifying, complicating, material-
grabbing, initiative-taking. One mechanism, sixteen axes.

TWO LEVELS, KEPT APART. This module answers a question about ONE move:
was there a real choice, and which character did he pick? Whether he
"reliably" picks it is a RATE over many such moves, and that belongs to
the conditioned-rate engine, which already compares a slice against the
same player's matched baseline and runs a significance test. Collapsing
the two would turn a single move into a personality claim, which is
exactly what the catalogue's MUST NOT FIRE clauses forbid.

A REAL CHOICE IS THE PRECONDITION. If only one move is sound, picking it
says nothing about anyone's style. So every reading here is conditioned
on at least two sound alternatives, taken from the engine's multi-PV, and
a position with one good move is skipped rather than scored.

STYLE IS NOT ERROR. Aggressive is not worse than solid. These produce
observations, never findings that drive training, which is the ruling in
the execution pack ("include descriptive style").

Everything below is computed from the board. The only engine input is the
set of sound alternatives, which the bus computes once per move and
shares with every detector that asks for it.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence

import chess

__all__ = ["MoveCharacter", "StyleChoice", "characterise", "choice_for"]

VALUE = {chess.PAWN: 100, chess.KNIGHT: 300, chess.BISHOP: 320,
         chess.ROOK: 500, chess.QUEEN: 900, chess.KING: 0}

# Within this much of the best move, a move counts as sound. A choice
# between moves this close is a preference, not an error.
SOUND_CP = 40.0


@dataclass(frozen=True)
class MoveCharacter:
    """The character of one candidate move, all read off the board."""
    uci: str
    is_capture: bool
    is_check: bool
    is_forcing: bool            # capture or check
    is_quiet: bool
    gives_material: bool        # moves a man onto a square it can be taken
                                # on for less than its value: a sacrifice
    takes_material: bool
    is_even_trade: bool         # capture of roughly equal value
    keeps_tension: bool         # leaves at least one capture available
    simplifies: bool            # removes a piece from the board
    trades_queens: bool
    develops: bool              # a minor piece off its home square
    is_pawn_grab: bool          # wins a pawn and nothing else
    creates_threat: bool        # attacks a man it was not attacking before
    piece_count_after: int


def _attacked_enemy_men(board: chess.Board, colour: chess.Color) -> set:
    out = set()
    for sq, piece in board.piece_map().items():
        if piece.color == colour:
            continue
        if board.is_attacked_by(colour, sq):
            out.add(sq)
    return out


def characterise(board: chess.Board, move: chess.Move) -> MoveCharacter:
    """Read one candidate move's character. No engine, no evaluation."""
    mover = board.turn
    piece = board.piece_at(move.from_square)
    victim = board.piece_at(move.to_square)
    is_capture = board.is_capture(move)
    is_check = board.gives_check(move)

    before_threats = _attacked_enemy_men(board, mover)
    after = board.copy(stack=False)
    after.push(move)
    after_threats = _attacked_enemy_men(after, mover)

    moved_value = VALUE.get(piece.piece_type, 0) if piece else 0
    taken_value = VALUE.get(victim.piece_type, 0) if victim else 0
    if is_capture and victim is None:          # en passant
        taken_value = VALUE[chess.PAWN]

    # a man landing where it can be taken for less than it is worth
    lands_hanging = (after.is_attacked_by(not mover, move.to_square)
                     and not after.is_attacked_by(mover, move.to_square))
    gives_material = bool(lands_hanging and moved_value > taken_value)

    keeps_tension = any(after.is_capture(m) for m in after.legal_moves)
    queens_before = (len(board.pieces(chess.QUEEN, chess.WHITE))
                     + len(board.pieces(chess.QUEEN, chess.BLACK)))
    queens_after = (len(after.pieces(chess.QUEEN, chess.WHITE))
                    + len(after.pieces(chess.QUEEN, chess.BLACK)))

    home = {chess.WHITE: 0, chess.BLACK: 7}[mover]
    develops = bool(
        piece is not None
        and piece.piece_type in (chess.KNIGHT, chess.BISHOP)
        and chess.square_rank(move.from_square) == home
        and chess.square_rank(move.to_square) != home)

    return MoveCharacter(
        uci=move.uci(),
        is_capture=is_capture,
        is_check=is_check,
        is_forcing=bool(is_capture or is_check),
        is_quiet=not (is_capture or is_check),
        gives_material=gives_material,
        takes_material=bool(is_capture),
        is_even_trade=bool(is_capture and abs(moved_value - taken_value) <= 60),
        keeps_tension=keeps_tension,
        simplifies=len(after.piece_map()) < len(board.piece_map()),
        trades_queens=queens_after < queens_before,
        develops=develops,
        is_pawn_grab=bool(is_capture and taken_value == VALUE[chess.PAWN]
                          and not is_check),
        creates_threat=bool(after_threats - before_threats),
        piece_count_after=len(after.piece_map()),
    )


@dataclass
class StyleChoice:
    """The choice he faced and the one he made."""
    had_choice: bool
    n_sound: int
    played: Optional[MoveCharacter] = None
    alternatives: List[MoveCharacter] = field(default_factory=list)

    def chose(self, axis: str) -> Optional[bool]:
        """Did he pick a move with this property WHEN ANOTHER SOUND MOVE
        LACKED IT? None when the axis was not actually in contention --
        if every sound move was a capture, taking one says nothing."""
        if not self.had_choice or self.played is None:
            return None
        mine = getattr(self.played, axis)
        others = [getattr(a, axis) for a in self.alternatives]
        if not others or all(o == mine for o in others):
            return None                      # no contrast, no reading
        return bool(mine)


def choice_for(board: chess.Board, played: chess.Move,
               multipv: Optional[Sequence] = None) -> StyleChoice:
    """Build the choice record from the engine's sound alternatives.

    `multipv` is the bus's shared list of (score, move), best first. With
    fewer than two sound moves there was no choice to read, and the
    record says so rather than scoring a forced move as a preference.
    """
    if not multipv:
        return StyleChoice(had_choice=False, n_sound=0)
    best = multipv[0][0]
    sound = [mv for score, mv in multipv if (best - score) <= SOUND_CP]
    if len(sound) < 2 or played not in sound:
        return StyleChoice(had_choice=False, n_sound=len(sound))
    return StyleChoice(
        had_choice=True,
        n_sound=len(sound),
        played=characterise(board, played),
        alternatives=[characterise(board, m) for m in sound if m != played],
    )
