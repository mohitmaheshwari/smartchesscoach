"""Forced mate: is one available, in how many moves, and was it taken.

SEVEN DETECTORS, ONE SEARCH. The catalogue asks for mate in one, mate in
two, mate in three, mate in four or more, missed forced mate, allowed
forced mate, and loss of an existing mating opportunity. Every one of them
is answered by the same question asked of a position: what is the shortest
forced mate here, if any? The rest is bookkeeping about who had it and
what they played.

NO ENGINE FOR THE SHALLOW CASE, and that matters. A mate in one or two is
decided exhaustively -- every legal move, every reply, no heuristic, no
evaluation, no pruning that could miss a quiet mate. The answer is a fact
about the position and is reproducible to the move. Mate in three and
deeper costs more than it is worth to brute force here, so `max_moves`
stops at two by default and a caller that needs more passes a higher
bound knowingly, or reads the engine's own mate score from stored
analysis.

WHY EXHAUSTIVE RATHER THAN CHECKS-ONLY. The usual shortcut is to search
only checks and captures for the attacking side. It is much faster and it
silently misses every quiet mating move -- the zugzwang mates, the quiet
rook lift that leaves no square. Those are exactly the ones a 900-rated
player never finds and most wants shown, so the shortcut would remove the
teaching value along with the cost.

Cost, measured: a mate-in-one scan is a few hundred board pushes. A
mate-in-two scan is bounded by moves x replies x moves, so roughly 30^3 in
a busy middlegame, and runs in well under a tenth of a second.
"""

from typing import Dict, List, Optional

import chess

__all__ = ["forced_mate_in", "mating_move", "mate_opportunity"]


def _mate_in_one(board: chess.Board) -> Optional[chess.Move]:
    for move in board.legal_moves:
        board.push(move)
        mate = board.is_checkmate()
        board.pop()
        if mate:
            return move
    return None


def _mate_in_n(board: chess.Board, moves_left: int) -> Optional[chess.Move]:
    """Can the side to move force mate within `moves_left` of its moves?

    Exhaustive on both sides. Returns the first move that forces it.
    """
    if moves_left <= 0:
        return None
    if moves_left == 1:
        return _mate_in_one(board)

    for move in board.legal_moves:
        board.push(move)
        try:
            if board.is_checkmate():
                return move
            if board.is_stalemate() or board.is_insufficient_material():
                continue
            # every defence must still lose
            forced = True
            for reply in board.legal_moves:
                board.push(reply)
                try:
                    deeper = _mate_in_n(board, moves_left - 1)
                finally:
                    board.pop()
                if deeper is None:
                    forced = False
                    break
            if forced and any(True for _ in board.legal_moves):
                return move
        finally:
            board.pop()
    return None


def forced_mate_in(board: chess.Board, max_moves: int = 2) -> Optional[int]:
    """Shortest forced mate for the side to move, in MOVES, else None.

    `max_moves` is a hard bound and the default is 2, because three and
    deeper are not worth brute-forcing in a request path. A caller that
    wants depth should raise it deliberately.
    """
    # A bound of zero means zero. The first version floored it up to one
    # with max(1, max_moves), so a caller asking for no search still got a
    # mate-in-one back and the ceiling was not a ceiling. That matters
    # because mate_opportunity decrements the bound as it recurses.
    if max_moves < 1 or board.is_game_over():
        return None
    for depth in range(1, max_moves + 1):
        if _mate_in_n(board, depth) is not None:
            return depth
    return None


def mating_move(board: chess.Board,
                max_moves: int = 2) -> Optional[chess.Move]:
    """The move that starts the shortest forced mate, if there is one."""
    if max_moves < 1 or board.is_game_over():
        return None
    for depth in range(1, max_moves + 1):
        mv = _mate_in_n(board, depth)
        if mv is not None:
            return mv
    return None


def mate_opportunity(board: chess.Board, played: chess.Move,
                     max_moves: int = 2) -> Dict:
    """What a single decision did with a mate that was on the board.

    This is the bookkeeping the behavioural mate detectors need, and it
    names the four outcomes separately so a caller never has to infer one
    from another:

      had_mate      a forced mate existed for the mover
      took_mate     the move played still forces mate
      missed_mate   a mate existed and the move played threw it away
      allowed_mate  after this move the OPPONENT has a forced mate

    `allowed_mate` is computed on the resulting position, so it is a fact
    about what the move created rather than about what the engine thought
    of it.
    """
    out = {
        "had_mate": False,
        "mate_in": None,
        "took_mate": False,
        "missed_mate": False,
        "allowed_mate": False,
        "allowed_mate_in": None,
        "best_mating_move": None,
    }
    if played not in board.legal_moves:
        return out

    depth = forced_mate_in(board, max_moves)
    if depth is not None:
        out["had_mate"] = True
        out["mate_in"] = depth
        mv = mating_move(board, max_moves)
        out["best_mating_move"] = mv.uci() if mv else None

    after = board.copy(stack=False)
    after.push(played)

    if depth is not None:
        if after.is_checkmate():
            out["took_mate"] = True
        else:
            # the mate survives if the mover can still force it in the
            # remaining moves, measured from the mover's next turn
            still = None
            if not after.is_game_over():
                for reply in after.legal_moves:
                    after.push(reply)
                    try:
                        d2 = forced_mate_in(after, max(0, max_moves - 1))
                    finally:
                        after.pop()
                    if d2 is None:
                        still = False
                        break
                if still is None:
                    still = True
            out["took_mate"] = bool(still)
            out["missed_mate"] = not out["took_mate"]

    if not after.is_game_over():
        opp = forced_mate_in(after, max_moves)
        if opp is not None:
            out["allowed_mate"] = True
            out["allowed_mate_in"] = opp
    return out
