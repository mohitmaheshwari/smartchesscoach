"""Choose the first-lesson positions, and prove the sentence said about each.

docs/meet_your_coach_scope.md, Scene 3. The probe bank (data/probe_items.json)
knows the right answer to each position but not WHY, and a student who answers
needs a reason. This script keeps only the items whose reason can be proved on
the board, and writes that reason down.

Two independent checks stand behind every sentence:
  1. the answer itself is Lichess's verified puzzle move (the bank's truth);
  2. the reason is checked here against EVERY legal reply, by
     services.tactic_payoff.forced_material_gain (the existing prover) plus a
     capture search that also counts what they take back. The prover alone
     stops one capture early, so a piece it calls won can be defended.

An item that passes neither template is dropped, never served with a vaguer
sentence. Nothing here uses an engine or a language model.

    python scripts/build_onboarding_moments.py
"""

from __future__ import annotations

import json
import os
import sys
from typing import Any, Dict, List, Optional, Tuple

import chess

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from services.tactic_payoff import forced_material_gain, material_balance  # noqa: E402

BANK = os.path.join(HERE, "data", "probe_items.json")
OUT = os.path.join(HERE, "data", "onboarding_moments.json")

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
    if proved is None or proved < MIN_GAIN_CP or net_gain(board, move) < MIN_GAIN_CP:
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
    if victim is not None and victim.piece_type != chess.PAWN and net_gain(board, move) >= MIN_GAIN_CP:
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


def explain_item(row: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    board = chess.Board(row["fen"])
    task, control = row["task"], row["control_kind"]
    if task == "concept_discrimination":
        knight_moves = [m for m in board.legal_moves
                        if board.piece_type_at(m.from_square) == chess.KNIGHT]
        forks = [m for m in knight_moves if is_proved_fork(board, m)]
        if control == "real":
            if len(forks) != 1:
                return None
            return {"moment": "notice", "why": fork_sentence(board, forks[0]), "move": forks[0].uci()}
        loose = [m for m in knight_moves if len(fork_targets(board, m)) >= 2]
        if not knight_moves or loose:
            return None
        return {"moment": "notice", "move": "",
                "why": "None of your knight moves here attacks two pieces worth winning at once."}
    if task == "board_move":
        move = chess.Move.from_uci(row["accept"][0])
        why = explain_best_move(board, move)
        return {"moment": "move", "why": why, "move": move.uci()} if why else None
    if task == "opponent_reply" and control == "real":
        reply = chess.Move.from_uci(row["accept"][0])
        why = explain_reply(board, reply, chess.Move.from_uci(row["context_move"]))
        return {"moment": "reply", "why": why, "move": reply.uci()} if why else None
    return None


def build() -> Dict[str, Any]:
    with open(BANK, encoding="utf-8") as fh:
        rows = json.load(fh)["items"]
    items = {}
    for row in rows:
        found = explain_item(row)
        if found:
            items[row["item_id"]] = {**found, "rating": int(row["rating"])}
    return {"generated_by": "backend/scripts/build_onboarding_moments.py",
            "note": "every 'why' is checked against all legal replies; see the script",
            "items": dict(sorted(items.items()))}


if __name__ == "__main__":
    data = build()
    with open(OUT, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(data, fh, indent=1, ensure_ascii=False)
        fh.write("\n")
    from collections import defaultdict
    by = defaultdict(list)
    for it in data["items"].values():
        by[it["moment"]].append(it["rating"])
    for k, v in sorted(by.items()):
        print(k, len(v), "ratings", sorted(v))
