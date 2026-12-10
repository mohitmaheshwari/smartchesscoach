"""Why the student's move was good, in a game on the second Play with Coach page.

The coach used to speak only when something went wrong, so a student who played
three good moves sat across from an empty box. This gives one sentence, proved
on the board as it stands after the coach's reply, and only when it is news:
each kind of thing is said once in a game. Nothing here is praise on its own.
"""
from __future__ import annotations

import re
from typing import Any, Dict, Mapping, Optional, Tuple

import chess

from services.caption_facts import legal_exchange_gain
from services.coach_move_answer import (
    _HOME_MINOR,
    _as_if_to_move,
    _attacked,
    _in_real_danger,
    _value,
    coach_threat,
    material_lost_on,
)

_GOOD = {"good", "excellent"}
_MIDDLE = {chess.D4, chess.E4, chess.D5, chess.E5}
# Bringing pieces out is news at the start of a game, not at move twenty.
_OPENING_MOVES = 10

Found = Optional[Tuple[str, str]]


def _name(board: chess.Board, square: chess.Square) -> str:
    return chess.piece_name(board.piece_type_at(square))


def _on(board: chess.Board, square: chess.Square) -> str:
    return f"{_name(board, square)} on {chess.square_name(square)}"


def _ahead(board: chess.Board, side: chess.Color) -> int:
    return sum(_value(board, s) * (1 if board.color_at(s) == side else -1)
               for s in chess.SquareSet(board.occupied))


def _took(board: chess.Board, move: chess.Move, reply: chess.Move, now: chess.Board,
          i_took_on: Optional[chess.Square], earlier: Optional[chess.Board]) -> Found:
    if not board.is_capture(move) or reply.to_square == move.to_square:
        return None
    me = board.turn
    taken = "pawn" if board.is_en_passant(move) else _name(board, move.to_square)
    after = board.copy(stack=False)
    after.push(move)
    if i_took_on == move.to_square:
        # When I have just taken something else, "I took something" would be read as that.
        return None if after.is_capture(reply) else (
            "took_back", "I took something of yours, and you took back straight away.")
    # Nothing is won when my move before it, or my answer, took as much.
    start = earlier if earlier is not None else board
    if _ahead(now, me) - _ahead(start, me) < 100:
        return None
    # A pawn cannot step back: if I take it next, they have won nothing.
    if now.piece_type_at(move.to_square) == chess.PAWN and _could_take(now, move.to_square):
        return None
    if (legal_exchange_gain(board, move.to_square, me, first_move=move) >= 100
            and not any(m.to_square == move.to_square for m in after.legal_moves)):
        # A piece is still news after a pawn was.
        return f"won_{taken}", f"You took my {taken}, and nothing of mine could take back."
    return None


def _could_take(board: chess.Board, square: chess.Square) -> bool:
    """The piece there is lost a pawn's worth or more if the other side takes next."""
    view = _as_if_to_move(board, not board.color_at(square))
    return bool(view) and legal_exchange_gain(view, square, view.turn) >= 100


def _saved(board: chess.Board, move: chess.Move, now: chess.Board) -> Found:
    me = board.turn
    after = board.copy(stack=False)
    after.push(move)
    danger = [s for s in chess.SquareSet(board.occupied_co[me])
              if board.piece_type_at(s) not in (chess.PAWN, chess.KING)
              and _in_real_danger(board, s)]
    for square in danger:
        stands = move.to_square if square == move.from_square else square
        # Safe by the student's own move, and not only because of what I played.
        if any(at.piece_at(stands) != board.piece_at(square) or _in_real_danger(at, stands)
               for at in (after, now)):
            return None
    if not danger:
        return None
    square = max(danger, key=lambda s: _value(board, s))
    return "saved", f"I was attacking your {_name(board, square)}, and you saved it."


def _attacks(board: chess.Board, move: chess.Move, reply: chess.Move,
             now: chess.Board) -> Found:
    targets = [chess.parse_square(s)
               for s in re.findall(r"\bon ([a-h][1-8])\b", coach_threat(board, move) or "")]
    after = board.copy(stack=False)
    after.push(move)

    def by_this_move(target: chess.Square) -> bool:
        """It is this move that attacks it: a king stepping out of check attacks nothing."""
        was = board.attackers(board.turn, target)
        return any(s not in was and not (s == move.to_square and move.from_square in was)
                   for s in after.attackers(board.turn, target))
    targets = [s for s in targets if by_this_move(s)]
    if not targets:
        return None
    if len(targets) == 1 and reply.from_square == targets[0] and not after.is_capture(reply):
        if _in_real_danger(now, reply.to_square):
            return None                          # it is no better off where it went
        return "attack", f"You attacked my {_name(after, targets[0])}, so I moved it."
    still = [s for s in targets if now.piece_at(s) and now.color_at(s) != board.turn
             and material_lost_on(now, s)]
    if len(still) == 2:
        return "attack_two", f"You’re attacking my {_on(now, still[0])} and my {_on(now, still[1])} at once."
    if still:
        return "attack", f"You’re attacking my {_on(now, still[0])}."
    return None


def _came_out(board: chess.Board, move: chess.Move, now: chess.Board) -> Found:
    me = board.turn
    kind = board.piece_type_at(move.from_square)
    if (kind not in (chess.KNIGHT, chess.BISHOP) or move.from_square not in _HOME_MINOR[me]
            or now.piece_at(move.to_square) != chess.Piece(kind, me)
            or _in_real_danger(now, move.to_square)):
        return None
    lead = f"Your {chess.piece_name(kind)} comes out"
    view = _as_if_to_move(now, me)
    castle_now = view is not None and any(view.is_castling(m) for m in view.legal_moves)
    castle_before = any(board.is_castling(m) for m in board.legal_moves)
    if castle_now and not castle_before:
        return "can_castle", f"{lead}, and now you can castle."
    hits = _attacked(now, move.to_square)
    if hits:
        target = max(hits, key=lambda s: (_value(now, s), -s))
        return "piece_out", f"{lead} and looks at my {_on(now, target)}."
    if now.attacks(move.to_square) & chess.SquareSet(_MIDDLE):
        return "piece_out", f"{lead} and watches the middle of the board."
    return None


def _middle_pawn(board: chess.Board, move: chess.Move, now: chess.Board) -> Found:
    if (board.piece_type_at(move.from_square) != chess.PAWN or board.is_capture(move)
            or move.to_square not in _MIDDLE
            or abs(move.to_square - move.from_square) != 16
            or now.piece_at(move.to_square) != chess.Piece(chess.PAWN, board.turn)):
        return None
    rank = chess.square_rank(move.from_square) + (-1 if board.turn == chess.WHITE else 1)
    bishop = chess.square(5 if chess.square_file(move.to_square) == 4 else 2, rank)
    frees = (now.piece_at(bishop) == chess.Piece(chess.BISHOP, board.turn)
             and not any(m.from_square == bishop for m in board.legal_moves))
    if not frees:
        return "middle_pawn", "Your pawn takes a place in the middle of the board."
    return "middle_pawn", "Your pawn takes a place in the middle, and lets your bishop out."


def good_move(board: chess.Board, move: chess.Move, reply: chess.Move,
              i_took_on: Optional[chess.Square] = None,
              earlier: Optional[chess.Board] = None) -> Found:
    """(kind, sentence) about a good move, true after the coach's reply.

    ``i_took_on`` is where the coach's move before it made a capture, and
    ``earlier`` the board that move was played on."""
    now = board.copy(stack=False)
    now.push(move)
    i_take = now.is_capture(reply)
    now.push(reply)
    if now.is_game_over():
        return None
    took = _took(board, move, reply, now, i_took_on, earlier)
    if i_take:
        return took  # what I have just taken is all they will look at
    if board.is_castling(move):
        if now.is_check():
            return None
        if not now.pieces(chess.QUEEN, not board.turn):
            return "castled", "You castled, so your rook comes closer to the middle."
        return "castled", "You castled, so your king is safer now."
    found = (took
             or _saved(board, move, now)
             or _attacks(board, move, reply, now))
    if not found and board.fullmove_number <= _OPENING_MOVES:
        found = _came_out(board, move, now) or _middle_pawn(board, move, now)
    return found


def _my_move_before(item: Mapping[str, Any]) -> Tuple[Optional[chess.Square], chess.Board]:
    """(where it captured, the board it was played on)."""
    before = chess.Board(str(item.get("fen_before") or ""))
    move = before.parse_uci(str(item["uci"]))
    return (move.to_square if before.is_capture(move) else None), before


def good_move_for_player(session_doc: Mapping[str, Any]) -> Optional[Dict[str, str]]:
    """What to say about the move the student just made, if it was good and it
    is something the coach has not said in this game. It carries the position
    it is about, so the page never shows it over a later one."""
    if (
        session_doc.get("experience_version") != "unified_v1"
        or session_doc.get("game_mode") != "coach"
        or session_doc.get("status") == "completed"
        or session_doc.get("evidence_mode") == "checkpoint_unassisted"
        or session_doc.get("opening_practice")
    ):
        return None
    moves = session_doc.get("move_history") or []
    if len(moves) < 2 or moves[-1].get("by") != "coach" or moves[-2].get("by") != "player":
        return None
    good = {
        str(item.get("move_key"))
        for item in session_doc.get("coaching_decisions") or []
        if item.get("eval_valid") and item.get("move_quality") in _GOOD
    }
    last, said = len(moves) - 2, set()
    if f"{last}:{moves[last].get('uci')}" not in good:
        return None
    try:
        for index, item in enumerate(moves[:-1]):
            if (item.get("by") != "player" or f"{index}:{item.get('uci')}" not in good
                    or moves[index + 1].get("by") != "coach"):
                continue
            board = chess.Board(str(item.get("fen_before") or ""))
            found = good_move(
                board, board.parse_uci(str(item["uci"])),
                chess.Move.from_uci(str(moves[index + 1]["uci"])),
                *(_my_move_before(moves[index - 1]) if index else ()),
            )
            if not found:
                continue
            if index == last:
                fen = str(session_doc.get("current_fen") or "")
                board.push_uci(str(item["uci"]))
                board.push_uci(str(moves[-1]["uci"]))
                if found[0] in said or fen.split()[:2] != board.fen().split()[:2]:
                    return None
                return {"fen": fen, "text": found[1]}
            said.add(found[0])
    except (KeyError, TypeError, ValueError):
        return None
    return None
