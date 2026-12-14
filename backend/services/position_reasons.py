"""Why a move is good, said only when the board proves it.

Used for the first lesson: its positions (scripts/build_onboarding_moments.py)
and the moment shown from a new student's own game (services/first_discovery).

The reason is checked against EVERY legal reply, by
services.tactic_payoff.forced_material_gain (the existing prover) plus a
capture search that also counts what they take back. The prover alone stops
one capture early, so a piece it calls won can be defended.

A move that fits none of the sentences here gets None, never a vaguer
sentence. Nothing here uses an engine or a language model.
"""

from __future__ import annotations

from typing import List, Optional, Tuple

import chess

from services.tactic_payoff import forced_material_gain, material_balance

# Two pawns' worth: the smallest gain a fork or capture sentence may claim
# (a knight for a rook). Below it "you win something" is not worth teaching.
MIN_GAIN_CP = 200
CAPTURE_DEPTH = 6
VALUE = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3, chess.ROOK: 5, chess.QUEEN: 9, chess.KING: 100}


def _name(piece_type: int) -> str:
    return chess.piece_name(piece_type)


def _capture_search(board: chess.Board, depth: int, alpha: int, beta: int) -> int:
    """Best material the side to move can reach by captures, from its own side.

    It may stop at any point, unless it is in check, when every way out of the
    check is tried. Counts the opponent's recaptures, which is the point."""
    if board.is_checkmate():
        return -1_000_000
    best = material_balance(board, board.turn)
    in_check = board.is_check()
    if depth == 0:
        return best
    if in_check:
        moves = list(board.legal_moves)
        best = -1_000_000
    else:
        if best >= beta:
            return best
        moves = [m for m in board.legal_moves if board.is_capture(m) or m.promotion]
    alpha = max(alpha, best)
    for m in moves:
        nxt = board.copy(stack=False)
        nxt.push(m)
        score = -_capture_search(nxt, depth - 1, -beta, -alpha)
        best = max(best, score)
        alpha = max(alpha, score)
        if alpha >= beta:
            break
    return best


def net_gain(board: chess.Board, move: chess.Move) -> int:
    """Material this move keeps against the best reply, counting recaptures."""
    me = board.turn
    base = material_balance(board, me)
    after = board.copy(stack=False)
    after.push(move)
    if after.is_checkmate():
        return 1_000_000
    worst: Optional[int] = None
    for reply in after.legal_moves:
        nxt = after.copy(stack=False)
        nxt.push(reply)
        if nxt.is_checkmate():
            return -1_000_000
        gain = _capture_search(nxt, CAPTURE_DEPTH, -2_000_000, 2_000_000) - base
        worst = gain if worst is None else min(worst, gain)
    return worst if worst is not None else 0


def nets_at_least(board: chess.Board, move: chess.Move, floor: int) -> bool:
    """`net_gain(board, move) >= floor`, without working out by how much.

    Same search, stopped as soon as one reply answers the question. A page
    waits for this one."""
    me = board.turn
    after = board.copy(stack=False)
    after.push(move)
    if after.is_checkmate():
        return True
    # net_gain's own value when there is no reply at all (stalemate) is 0.
    if not any(after.legal_moves):
        return 0 >= floor
    need = material_balance(board, me) + floor
    for reply in after.legal_moves:
        nxt = after.copy(stack=False)
        nxt.push(reply)
        if nxt.is_checkmate() or _capture_search(nxt, CAPTURE_DEPTH, need - 1, need) < need:
            return False
    return True


def fork_targets(board: chess.Board, move: chess.Move) -> List[Tuple[int, int]]:
    """(square, piece type) the moved piece hits at once, worth hitting."""
    me = board.turn
    mover = board.piece_at(move.from_square).piece_type
    after = board.copy(stack=False)
    after.push(move)
    out = []
    for sq in after.attacks(move.to_square):
        p = after.piece_at(sq)
        if p is None or p.color == me or p.piece_type == chess.PAWN:
            continue
        undefended = not after.attackers(not me, sq)
        if p.piece_type == chess.KING or VALUE[p.piece_type] > VALUE[mover] or undefended:
            out.append((sq, p.piece_type))
    return sorted(out, key=lambda t: -VALUE[t[1]])


def is_proved_fork(board: chess.Board, move: chess.Move) -> bool:
    """Two things hit at once, and whatever they reply the piece takes one."""
    targets = fork_targets(board, move)
    if len(targets) < 2:
        return False
    proved = forced_material_gain(board, move, must_capture_on={sq for sq, _ in targets})
    if proved is None or proved < MIN_GAIN_CP or not nets_at_least(board, move, MIN_GAIN_CP):
        return False
    after = board.copy(stack=False)
    after.push(move)
    squares = {sq for sq, t in targets if t != chess.KING}
    for reply in after.legal_moves:
        nxt = after.copy(stack=False)
        nxt.push(reply)
        if not any(m.from_square == move.to_square and m.to_square in squares and nxt.is_capture(m)
                   for m in nxt.legal_moves):
            return False
    return True


def fork_sentence(board: chess.Board, move: chess.Move) -> str:
    piece = _name(board.piece_at(move.from_square).piece_type)
    sq = chess.square_name(move.to_square)
    targets = fork_targets(board, move)
    first, second = targets[0], targets[1]
    if first[1] == chess.KING:
        return (f"Your {piece} goes to {sq}. It gives check and attacks the {_name(second[1])} "
                f"on {chess.square_name(second[0])} at the same time, so they can't save both.")
    a, b = _name(first[1]), _name(second[1])
    both = f"both {a}s" if a == b else f"the {a} and the {b}"
    return f"Your {piece} goes to {sq} and attacks {both} at once. They can only save one."


def explain_best_move(board: chess.Board, move: chess.Move) -> Optional[str]:
    piece = _name(board.piece_at(move.from_square).piece_type)
    sq = chess.square_name(move.to_square)
    after = board.copy(stack=False)
    after.push(move)
    if move.promotion or board.is_castling(move) or board.is_en_passant(move):
        return None
    if after.is_checkmate():
        mates = 0
        for m in board.legal_moves:
            nxt = board.copy(stack=False)
            nxt.push(m)
            mates += nxt.is_checkmate()
        # The bank accepts one move, so a second mate would be marked wrong.
        return (f"Your {piece} goes to {sq}, and it's checkmate. The king has no way out."
                if mates == 1 else None)
    if is_proved_fork(board, move):
        return fork_sentence(board, move)
    victim = board.piece_at(move.to_square)
    if victim is not None and victim.piece_type != chess.PAWN and nets_at_least(board, move, MIN_GAIN_CP):
        took = f"Your {piece} takes the {_name(victim.piece_type)} on {sq}"
        if any(r.to_square == move.to_square for r in after.legal_moves):
            return f"{took}. Even if they take back, you come out ahead."
        return f"{took}, and nothing can take it back."
    return None


def explain_reply(board: chess.Board, reply: chess.Move, played: chess.Move) -> Optional[str]:
    """`board` has the opponent to move, after the student's `played`."""
    piece = _name(board.piece_at(reply.from_square).piece_type)
    legal = list(board.legal_moves)
    if len(legal) == 1:
        return f"They have only one legal move here: the {piece} to {chess.square_name(reply.to_square)}."
    takers = [m for m in legal if m.to_square == played.to_square]
    if reply.to_square == played.to_square and len(takers) == 1:
        mine = _name(board.piece_at(played.to_square).piece_type)
        sq = chess.square_name(reply.to_square)
        return f"Their {piece} takes your {mine} on {sq}."
    return None


# ── "notice" questions other than the knight fork ────────────────────────
# A Yes/No question is only as honest as its "No" positions, so each kind has
# a proof for "yes" AND an exhaustive proof for "no", from the same search.

def mating_moves(board: chess.Board) -> List[chess.Move]:
    """Every legal move that is checkmate at once."""
    out = []
    for m in board.legal_moves:
        nxt = board.copy(stack=False)
        nxt.push(m)
        if nxt.is_checkmate():
            out.append(m)
    return out


def free_piece_captures(board: chess.Board) -> List[chess.Move]:
    """Captures of a knight or bigger that keep at least that piece's whole
    worth against every reply, recaptures and x-rays included (nets_at_least).
    Biggest piece first.

    A capture that is also checkmate is left out: the lesson there is the
    mate, and calling it "free" teaches the wrong idea. It belongs to
    mating_moves."""
    from services.caption_facts import PIECE_VALUE_CP
    mates = set(mating_moves(board))
    out = []
    for m in board.legal_moves:
        if not board.is_capture(m) or board.is_en_passant(m):
            continue
        victim = board.piece_at(m.to_square)
        if victim is None or victim.piece_type in (chess.PAWN, chess.KING):
            continue
        if m in mates:
            continue
        if nets_at_least(board, m, PIECE_VALUE_CP[victim.piece_type]):
            out.append(m)
    return sorted(out, key=lambda m: (-VALUE[board.piece_at(m.to_square).piece_type], m.uci()))


def nothing_to_take(board: chess.Board) -> bool:
    """No capture at all, of a pawn or anything else, keeps even a pawn's worth
    against every reply. The "No" of "can you take something for free"."""
    from services.caption_facts import PIECE_VALUE_CP
    return not any(nets_at_least(board, m, PIECE_VALUE_CP[chess.PAWN])
                   for m in board.legal_moves if board.is_capture(m))


def mate_sentence(board: chess.Board, move: chess.Move) -> str:
    piece = _name(board.piece_at(move.from_square).piece_type)
    return f"Your {piece} goes to {chess.square_name(move.to_square)}, and it's checkmate. The king has no way out."


def free_piece_sentence(board: chess.Board, move: chess.Move) -> str:
    piece = _name(board.piece_at(move.from_square).piece_type)
    victim = _name(board.piece_at(move.to_square).piece_type)
    sq = chess.square_name(move.to_square)
    after = board.copy(stack=False)
    after.push(move)
    if any(r.to_square == move.to_square for r in after.legal_moves):
        return f"Your {piece} takes the {victim} on {sq}. Even if they take back, you come out ahead."
    return f"Your {piece} takes the {victim} on {sq}, and nothing can take it back."
