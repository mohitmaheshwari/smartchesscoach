"""Prove from the board that nothing of the student's is attacked.

Play with Coach told a student "Nothing of yours is attacked." from a
caption file, which has no access to the position at all. An absence is
as much a claim as a presence, so it needs proving before it is said.

This proves it the cheap way, from the board only: no engine, no model,
no database. Three things must all hold, and the first one is checked
first because it is nearly free and it fails in most positions -- so the
dearer work below it only runs on a board that is already quiet:

  1. no piece of the student's stands on a square the coach attacks,
     and the student is not in check;
  2. with the coach to move, no capture of theirs wins a pawn or more
     (counted by `legal_exchange_gain`, which plays the whole exchange
     out, so x-rays and king recaptures count);
  3. the coach has no check at all, and no knight or queen move that
     forks (`_immediate_fork`, which rejects a fork whose own piece can
     just be taken).

Condition 3 is deliberately blunt: a coach with a check in hand is not a
quiet board for a 600-1500 player, whether or not the check wins
anything. Anything this cannot prove is not said -- the caller words the
sentence differently rather than guessing.

What it does NOT prove: a quiet, non-forking move that wins material two
or more moves later. That needs a search, and a search needs the engine.
"""
from __future__ import annotations

import time
from typing import Optional

import chess

# A pawn is material. Below that is not worth a sentence.
WINS_MATERIAL = 100

# The whole proof gets this long, and then it gives up and says nothing.
# Measured over 2,400 positions from data/lichess/lichess_opening_tactics.json
# and 600 from random play: median 0.06 ms, 95th 0.4 ms -- but one position in
# 2,400 took 134 ms playing out the exchanges, which is why there is a clock
# here at all. It is checked between steps, so a single step can run over.
BUDGET_MS = 25.0

# The pieces whose moves are checked for a fork. Knight and queen are
# what forks at this level, and the scan is the dearest step here.
FORKS_WITH = (chess.KNIGHT, chess.QUEEN)


def _a_piece_stands_attacked(board: chess.Board, student: chess.Color) -> bool:
    """Is any piece of the student's on a square the coach attacks?"""
    coach = not student
    for square, piece in board.piece_map().items():
        if piece.color != student or piece.piece_type == chess.KING:
            continue
        if board.is_attacked_by(coach, square):
            return True
    return False


def _with_them_to_move(board: chess.Board, coach: chess.Color) -> Optional[chess.Board]:
    """The same position with the coach to move, or None if that is not one."""
    if board.turn == coach:
        return board
    position = board.copy(stack=False)
    position.turn = coach
    position.ep_square = None
    # If the student was giving check, the coach never gets this move.
    if position.is_check() or not position.is_valid():
        return None
    return position


def _a_capture_wins(position: chess.Board, coach: chess.Color, until: float) -> bool:
    from services.caption_facts import legal_exchange_gain

    squares = {m.to_square for m in position.legal_moves if position.is_capture(m)}
    for square in squares:
        if time.perf_counter() > until:
            return True  # out of time -> not proved -> not said
        try:
            if legal_exchange_gain(position, square, coach) >= WINS_MATERIAL:
                return True
        except Exception:
            return True  # cannot count it -> cannot call the board quiet
    return False


def _a_check_or_fork_is_there(position: chess.Board, until: float) -> bool:
    from services.pv_tactical_analyzer import _immediate_fork

    for move in position.legal_moves:
        if position.gives_check(move):
            return True
        piece = position.piece_at(move.from_square)
        if piece is None or piece.piece_type not in FORKS_WITH:
            continue
        if time.perf_counter() > until:
            return True
        try:
            if _immediate_fork(position, move) is not None:
                return True
        except Exception:
            return True
    return False


def nothing_of_the_students_is_attacked(
    board: chess.Board,
    student: chess.Color,
) -> bool:
    """True only when proved. False when anything is attacked, when a capture
    or a fork wins material, when the coach has a check, or when any step of
    the proof could not be run.

    `board` is the position after the coach's move; `student` is the colour
    the person is playing.
    """
    until = time.perf_counter() + BUDGET_MS / 1000.0
    try:
        if board.is_check() and board.turn == student:
            return False
        if _a_piece_stands_attacked(board, student):
            return False
        coach = not student
        position = _with_them_to_move(board, coach)
        if position is None:
            return False
        if _a_capture_wins(position, coach, until):
            return False
        if _a_check_or_fork_is_there(position, until):
            return False
        return True
    except Exception:
        return False
