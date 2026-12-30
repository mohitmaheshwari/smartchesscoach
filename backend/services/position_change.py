"""What one move changed on the board: the facts a coach would point at.

One pure function, `changes(fen_before, move_uci)`, and no engine. It is the
single place these facts are computed: the move rows (move_observation_deriver,
schema 29) store them, and the coach reading's pack (coach_game_pack) prints
them with an id the AI has to cite. Two callers, one answer.

Why it exists (HUMAN_COACHING_INTELLIGENCE, SCOPE_1_4_2, signed 30 Dec): the
rows already said that 10.dxe4 made a threat on d5, but not WHY -- the pawn left
d3 and the queen on d1 now saw the knight -- and not that the knight was still
loose after 10...Rxe4. Those two facts are the coaching observation.

Kinds, each with plain words in `text`:
  capture            the move took a piece
  new_attack         the moved piece now attacks an enemy piece
  line_opened        a piece that did NOT move now attacks an enemy piece,
                     because the square the move left was in between
  moved_into_attack  the moved piece now stands where an enemy piece attacks it
  now_winnable       a piece can now be won by exchange (it could not before)
  still_winnable     it could be won before this move and still can
  no_longer_winnable it could be won before and now cannot
  now_undefended     a piece that had a defender has none now

"Can be won" is counted with LEGAL captures on that square only: the side
that would capture takes, the other side may take back, either may stop, and
the best material result is the gain. Legal moves, so a pinned piece cannot
capture and a king can recapture where it is safe. The product's older
counter (services/pattern_confidence/see.py) leaves kings out entirely, so a
pawn guarded only by its king reads as free: the first test run (30 Dec, 5
games) found 131 false "can be won" facts that way, and that counter is not
used here. A threat on a piece of the side to move is counted as if that side
passed (a null move). Next to a check (before or after the move) nothing is
said about pieces that can be won: the side in check must answer it first.

The P22.1 case from the 30 Dec run: a rook that moves along a file is not a
"line opened" onto itself. A line is opened only onto a piece that did not
move (`target != move.to_square`); a moved piece that lands under attack is
`moved_into_attack`.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

import chess

SIDE = {chess.WHITE: "White", chess.BLACK: "Black"}
NAME = {chess.PAWN: "pawn", chess.KNIGHT: "knight", chess.BISHOP: "bishop",
        chess.ROOK: "rook", chess.QUEEN: "queen", chess.KING: "king"}

#: The smallest exchange gain that counts as "can be won": one pawn.
WIN_CP = 100


def piece_words(board: chess.Board, square: int) -> str:
    """"Black's knight on d5"."""
    piece = board.piece_at(square)
    if piece is None:
        return f"the square {chess.square_name(square)}"
    return f"{SIDE[piece.color]}'s {NAME[piece.piece_type]} on {chess.square_name(square)}"


def _attack_pairs(board: chess.Board) -> set:
    """(attacker square, target square) for every attack on an enemy piece.
    Kings are left out as targets: an attack on a king is a check."""
    out = set()
    for target, piece in board.piece_map().items():
        if piece.piece_type == chess.KING:
            continue
        for attacker in board.attackers(not piece.color, target):
            out.add((attacker, target))
    return out


_VALUE = {chess.PAWN: 100, chess.KNIGHT: 300, chess.BISHOP: 300,
          chess.ROOK: 500, chess.QUEEN: 900, chess.KING: 0}


def capture_gain(board: chess.Board, square: int, depth: int = 0) -> int:
    """Best material the side to move wins by legal captures on `square`,
    each side free to stop. Centipawns, never below 0."""
    target = board.piece_at(square)
    if target is None or target.piece_type == chess.KING or depth > 12:
        return 0
    best = 0
    for move in board.generate_legal_captures(to_mask=chess.BB_SQUARES[square]):
        after = board.copy(stack=False)
        after.push(move)
        best = max(best, _VALUE[target.piece_type] - capture_gain(after, square, depth + 1))
    return best


def winnable(board: chess.Board, color: chess.Color) -> Optional[Dict[int, int]]:
    """{square: gain in centipawns} for pieces of `color` the other side could
    win by legal captures on that square. When `color` is to move this is a
    threat (as if it passed). In check that cannot be asked: None."""
    if board.turn == color:
        if board.is_check():
            return None
        board = board.copy(stack=False)
        board.push(chess.Move.null())
    out: Dict[int, int] = {}
    for square, piece in board.piece_map().items():
        if piece.color != color or piece.piece_type == chess.KING:
            continue
        if not board.attackers(not color, square):
            continue
        gain = capture_gain(board, square)
        if gain >= WIN_CP:
            out[square] = gain
    return out


def _defended(board: chess.Board, color: chess.Color) -> set:
    return {sq for sq, p in board.piece_map().items()
            if p.color == color and p.piece_type != chess.KING
            and board.attackers(color, sq)}


def _gain_words(cp: int) -> str:
    pawns = cp // 100
    return f"{pawns} pawn" if pawns == 1 else f"{pawns} pawns"


def changes(fen_before: str, move_uci: str) -> List[Dict[str, Any]]:
    """The facts this move made true or stopped being true. Never raises:
    an unreadable position or move gives []."""
    try:
        before = chess.Board(fen_before)
        move = chess.Move.from_uci(move_uci)
        if move not in before.legal_moves:
            return []
    except Exception:                                      # noqa: BLE001
        return []
    after = before.copy(stack=False)
    after.push(move)
    mover = before.turn
    facts: List[Dict[str, Any]] = []

    def add(kind: str, text: str, **data: Any) -> None:
        facts.append({"kind": kind, "text": text, **data})

    if before.is_capture(move):
        taken = move.to_square
        if before.is_en_passant(move):
            taken = chess.square(chess.square_file(move.to_square),
                                 chess.square_rank(move.from_square))
        add("capture", f"{SIDE[mover]} takes {piece_words(before, taken)}.",
            square=chess.square_name(taken))

    old, new = _attack_pairs(before), _attack_pairs(after)
    for attacker, target in sorted(new - old):
        a_name, t_name = chess.square_name(attacker), chess.square_name(target)
        if attacker == move.to_square:
            add("new_attack", f"{piece_words(after, attacker)} now attacks "
                f"{piece_words(after, target)}.", attacker=a_name, target=t_name)
        elif target == move.to_square:
            add("moved_into_attack", f"{piece_words(after, target)} can be taken by "
                f"{piece_words(after, attacker)}.", attacker=a_name, target=t_name)
        elif move.from_square in chess.SquareSet(chess.between(attacker, target)):
            left = chess.square_name(move.from_square)
            add("line_opened", f"{piece_words(after, attacker)} now attacks "
                f"{piece_words(after, target)}: the move left {left}, which was "
                f"in between.", attacker=a_name, target=t_name, vacated=left)

    for color in (chess.WHITE, chess.BLACK):
        was, now = winnable(before, color), winnable(after, color)
        if was is None or now is None or before.is_check() or after.is_check():
            # A side in check must answer the check first, so "can be won now"
            # and "is now safe" both mislead there (17 of 1,038 facts in the
            # second test run, all of them next to a check). Nothing is said.
            was = now = {}
        other = SIDE[not color]
        to_move = after.turn == color
        for square in sorted(set(now) - set(was)):
            if to_move:
                text = (f"{piece_words(after, square)} is now under threat: {other} "
                        f"would win {_gain_words(now[square])} if {SIDE[color]} "
                        f"does nothing.")
            else:
                text = (f"{piece_words(after, square)} can now be won by {other}: "
                        f"the exchange gains {_gain_words(now[square])}.")
            add("now_winnable", text, square=chess.square_name(square),
                owner=SIDE[color], gain_cp=now[square])
        for square in sorted(set(now) & set(was)):
            if after.piece_at(square) != before.piece_at(square):
                continue
            add("still_winnable", f"{piece_words(after, square)} can still be won by "
                f"{other}: the exchange gains {_gain_words(now[square])}.",
                square=chess.square_name(square), owner=SIDE[color],
                gain_cp=now[square])
        for square in sorted(set(was) - set(now)):
            piece = after.piece_at(square)
            how = ("it is now safe" if piece is not None and piece == before.piece_at(square)
                   else "it was taken or moved")
            add("no_longer_winnable", f"{piece_words(before, square)} can no longer "
                f"be won ({how}).", square=chess.square_name(square), owner=SIDE[color])
        had = _defended(before, color)
        for square, piece in sorted(after.piece_map().items()):
            if (piece.color == color and piece.piece_type != chess.KING
                    and square in had and before.piece_at(square) == piece
                    and not after.attackers(color, square)):
                add("now_undefended", f"{piece_words(after, square)} has lost its "
                    f"last defender.", square=chess.square_name(square),
                    owner=SIDE[color])
    return facts


def piece_value_on(fen: str, square: str) -> Optional[int]:
    """Piece type number on a square, or None. A small helper for callers that
    filter facts by what stands on the target square."""
    try:
        piece = chess.Board(fen).piece_at(chess.parse_square(square))
    except Exception:                                      # noqa: BLE001
        return None
    return piece.piece_type if piece else None
