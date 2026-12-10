"""The plain answer to "Why did you play that?" in Play with Coach.

The coach used to answer most of these with "I can't explain that move
confidently, so I won't guess": the caption pipeline grades moves, and most of
the coach's moves are ordinary ones it has nothing to grade. A student who asks
why a piece moved is owed a plain reply, and the board always has one.

Every sentence here is read off the legal moves of this exact position. There
is no engine and no opinion: it says what the move does, never whether it was
good and never what the student should play next.
"""
from __future__ import annotations

import re
from typing import Optional

import chess

from services.caption_facts import (
    PIECE_VALUE_CP,
    _capture_is_refuted_elsewhere,
    _captured_value_for_legal_move,
    _promotion_gain_for_move,
    legal_exchange_gain,
)

# More than a pawn, after everything that can be taken back.
REAL_LOSS_CP = 100

_HOME_MINOR = {
    chess.WHITE: {chess.B1, chess.G1, chess.C1, chess.F1},
    chess.BLACK: {chess.B8, chess.G8, chess.C8, chess.F8},
}


def _name(board: chess.Board, square: chess.Square) -> str:
    return chess.piece_name(board.piece_at(square).piece_type)


def capture_backfires(
    board: chess.Board, capture: chess.Move, gain: int, owner: chess.Color,
) -> bool:
    """Does taking the piece hand ``owner`` more than it wins? By a capture
    somewhere else, by checkmate, by a new queen, or by a check that wins
    something next move."""
    if _capture_is_refuted_elsewhere(board, capture, gain, owner):
        return True
    # These answers come in place of taking back, so it is all the capture
    # took that they have to beat.
    took = (_captured_value_for_legal_move(board, capture)
            + _promotion_gain_for_move(capture))
    after = board.copy(stack=False)
    after.push(capture)
    for reply in list(after.legal_moves):
        work = after.copy(stack=False)
        work.push(reply)
        if work.is_checkmate():
            return True
        won = (_captured_value_for_legal_move(after, reply)
               + _promotion_gain_for_move(reply))
        if reply.promotion and (
            won - legal_exchange_gain(work, reply.to_square, work.turn) > took
        ):
            return True
        if work.is_check() and won + _least_won_after(work, owner) > took:
            return True
    return False


def _least_won_after(checked: chess.Board, owner: chess.Color) -> int:
    """What ``owner`` surely wins next move, whatever answers the check."""
    least = None
    for answer in list(checked.legal_moves):
        work = checked.copy(stack=False)
        taken = _captured_value_for_legal_move(checked, answer)
        work.push(answer)
        most = max((legal_exchange_gain(work, move.to_square, owner, first_move=move)
                    for move in list(work.legal_moves) if work.is_capture(move)),
                   default=0)
        net = max(most, 0) - taken
        least = net if least is None else min(least, net)
    return least or 0


def material_lost_on(
    board_after: chess.Board, square: chess.Square, already_won_cp: int = 0,
) -> int:
    """What the side to move really wins by taking on ``square``, in cp.

    ``already_won_cp`` is what the other side's last move just captured, so an
    even trade is not called a loss. Zero means no capture is proven to win
    anything: none is legal, the piece is protected well enough, or taking it
    costs more somewhere else on the board.
    """
    piece = board_after.piece_at(square)
    if piece is None or piece.color == board_after.turn:
        return 0
    best = 0
    for capture in list(board_after.legal_moves):
        if capture.to_square != square:
            continue
        gain = legal_exchange_gain(
            board_after, square, board_after.turn, first_move=capture,
        )
        if gain <= best:
            continue
        if capture_backfires(
            board_after, capture, gain - already_won_cp, piece.color,
        ):
            continue
        best = gain
    net = best - already_won_cp
    return net if net > REAL_LOSS_CP else 0


def _as_if_to_move(board: chess.Board, color: chess.Color) -> Optional[chess.Board]:
    """The same position with ``color`` to move, when that is a real position."""
    work = board.copy(stack=False)
    if work.turn != color:
        work.turn = color
        work.ep_square = None
    return work if work.is_valid() else None


def _attacked(board: chess.Board, by: chess.Square) -> set:
    """Enemy men the piece on ``by`` could legally take."""
    piece = board.piece_at(by)
    view = _as_if_to_move(board, piece.color) if piece else None
    if view is None:
        return set()
    return {
        m.to_square for m in view.legal_moves
        if m.from_square == by and view.piece_at(m.to_square)
        and view.piece_at(m.to_square).piece_type != chess.KING
    }


def _in_real_danger(board: chess.Board, square: chess.Square) -> bool:
    piece = board.piece_at(square)
    view = _as_if_to_move(board, not piece.color) if piece else None
    return bool(view and material_lost_on(view, square))


def _value(board: chess.Board, square: chess.Square) -> int:
    return PIECE_VALUE_CP.get(board.piece_at(square).piece_type, 0)


def _squares(squares) -> str:
    names = sorted(chess.square_name(s) for s in squares)
    return " and ".join(names)


def _can_take_every_attacker(after: chess.Board, square: chess.Square) -> bool:
    """Is all that attacks this piece there to be taken by the student, who is
    to move? Then it is not much of a threat, and pointing at it would hide
    the capture."""
    attackers = after.attackers(not after.turn, square)
    return bool(attackers) and all(material_lost_on(after, by) for by in attackers)


def _can_mate(board: chess.Board) -> bool:
    for move in list(board.legal_moves):
        board.push(move)
        mates = board.is_checkmate()
        board.pop()
        if mates:
            return True
    return False


# The coach's own words on the Play screen.  # allow-noncentral-caption
def coach_threat(board: chess.Board, move: chess.Move) -> Optional[str]:
    """What this coach move threatens, when the board proves it; else None.

    Only a threat this move makes: a piece that was already there to be taken
    is not news. A check says nothing here, because the board already does.
    """
    me = board.turn
    after = board.copy(stack=False)
    after.push(move)
    if after.is_game_over():
        return None
    mine = _as_if_to_move(after, me)
    if mine is None:
        return None
    # Not news when I could already mate and chose something else, and no help
    # to a student whose king is all they have left.
    if (_can_mate(mine) and not _can_mate(board)
            and after.occupied_co[not me] != after.kings & after.occupied_co[not me]):
        return "Careful: I'm threatening checkmate."
    hit = [
        square
        for square in chess.SquareSet(after.occupied_co[not me])
        if after.piece_type_at(square) not in (chess.PAWN, chess.KING)
        and material_lost_on(mine, square)
        and not material_lost_on(board, square)
        and not _can_take_every_attacker(after, square)
    ]
    if not hit:
        return None
    hit.sort(key=lambda square: -_value(after, square))
    named = " and ".join(
        f"your {_name(after, square)} on {chess.square_name(square)}"
        for square in hit[:2]
    )
    # I was in check, and have been attacking this since before it.
    if board.is_check() and all(
        after.attackers(me, square) == board.attackers(me, square)
        for square in hit[:2]
    ):
        return f"I'm still attacking {named}."
    return f"I'm attacking {named} now."


def _most_to_take(board: chess.Board) -> int:
    """The most the side to move can win by taking something, in cp."""
    return max(material_lost_on(board, square)
               for square in chess.SquareSet(board.occupied_co[not board.turn]))


def student_chance(after: chess.Board) -> bool:
    """Does the student, to move, have checkmate, or as much to take as I am
    threatening to take? My threat alone would point them away from it."""
    if _can_mate(after):
        return True
    mine = _as_if_to_move(after, not after.turn)
    theirs = _most_to_take(after)
    return bool(mine and theirs and not _can_mate(mine)
                and theirs >= _most_to_take(mine))


# These are the coach's words about its own move on the Play screen, not a
# caption about the student's game.  # allow-noncentral-caption
def coach_move_answer(
    board: chess.Board,
    move: chess.Move,
    previous_to_square: Optional[chess.Square] = None,
) -> str:
    """One or two plain sentences: what I played, and what it does."""
    if move not in board.legal_moves:
        raise ValueError("the move must be legal in this position")
    me = board.turn
    piece = board.piece_at(move.from_square)
    name = chess.piece_name(piece.piece_type)
    to_name = chess.square_name(move.to_square)
    after = board.copy(stack=False)
    after.push(move)
    castled = board.is_castling(move)
    captured = board.is_capture(move)

    # What I did.
    if castled:
        lead = "I castled, to move my king away from the middle."
    elif board.is_en_passant(move):
        lead = f"I took your pawn and landed on {to_name}."
    elif captured:
        lead = f"I took your {_name(board, move.to_square)} on {to_name} with my {name}."
    else:
        lead = f"I moved my {name} to {to_name}."
    if move.promotion:
        lead += f" It became a {chess.piece_name(move.promotion)}."

    def say(reason: str) -> str:
        return f"{lead} {reason}"

    # Why. The first thing that is true, most important first.
    if after.is_checkmate():
        return say("That's checkmate.")
    if board.is_check():
        return say("My king was in check, so I had to deal with that.")
    if after.is_check():
        return say("It gives check, so your king has to be dealt with first.")
    # What the page says this move threatens. Some other piece may be the one
    # attacking, so it is said before anything that calls the move quiet.
    threat = coach_threat(board, move)
    if threat and "checkmate" in threat:
        return say("Now I'm threatening checkmate.")
    if threat:
        threat = re.sub(r"^I'm (.+?)(?: now)?\.$", r"Now I'm \1.", threat)
    if castled:
        return lead
    if captured:
        if previous_to_square == move.to_square:
            return say("You had just taken something there, so I took back.")
        won = _captured_value_for_legal_move(board, move)
        if not any(r.to_square == move.to_square and after.is_capture(r)
                   for r in after.legal_moves):
            return say("You can't take back there.")
        if won > PIECE_VALUE_CP.get(piece.piece_type, 0):
            return say(f"It's worth more than my {name}.")
        return say(threat) if threat else lead

    mine_view = _as_if_to_move(after, me)
    hits = _attacked(after, move.to_square)
    threats = [s for s in hits
               if mine_view is not None and material_lost_on(mine_view, s)]
    if threats:
        target = max(threats, key=lambda s: _value(after, s))
        return say(f"Now it's attacking your {_name(after, target)} on "
                   f"{chess.square_name(target)}.")
    if (piece.piece_type not in (chess.KING, chess.PAWN)
            and _in_real_danger(board, move.from_square)
            and not material_lost_on(after, move.to_square)):
        return say("You could have taken it where it was, so I moved it away.")
    for square in after.attacks(move.to_square):
        guarded = after.piece_at(square)
        if (guarded and guarded.color == me
                and guarded.piece_type != chess.KING
                and _in_real_danger(board, square)
                and not material_lost_on(after, square)):
            return say(f"You were attacking my {_name(after, square)} on "
                       f"{chess.square_name(square)}, so now it's protected.")
    if threat:
        return say(threat)
    if (move.from_square in _HOME_MINOR[me]
            and piece.piece_type in (chess.KNIGHT, chess.BISHOP)):
        # Not "it hadn't moved yet": a knight can go home and come out again.
        return say("It was on my back row, so I'm bringing it into the game.")
    newly = hits - _attacked(board, move.from_square)
    if newly:
        target = max(newly, key=lambda s: _value(after, s))
        return say(f"From there it's pointing at your {_name(after, target)} "
                   f"on {chess.square_name(target)}.")
    if piece.piece_type == chess.PAWN:
        watched = [s for s in after.attacks(move.to_square)
                   if after.piece_at(s) is None]
        if watched:
            return say(f"It guards {_squares(watched)}.")
    if piece.piece_type == chess.ROOK and not (
        after.pieces(chess.PAWN, me) | after.pieces(chess.PAWN, not me)
    ) & chess.BB_FILES[chess.square_file(move.to_square)]:
        return say("There are no pawns in its way on that line.")
    if not hits:
        return say("It's a quiet move: it isn't attacking anything of yours.")
    target = max(hits, key=lambda s: _value(after, s))
    return say(f"It's still pointing at your {_name(after, target)} on "
               f"{chess.square_name(target)}.")


__all__ = ["REAL_LOSS_CP", "capture_backfires", "coach_move_answer", "coach_threat",
           "material_lost_on", "student_chance"]
