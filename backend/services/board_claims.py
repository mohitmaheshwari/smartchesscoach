"""Board checks for every chess claim the coach writes in its own words.

Ported unchanged from the Step 1 checker (chessguru_tasks/FOUNDATION/m1/queries/
board_claims.py, the one 9A/9B ran over every objective file, 0 fails) so the
objective writer (coaching_objective.write_objective, Step 9C) refuses the
same claims the coach pass refused. python-chess only: a claim type it does
not know -- an engine score among them -- is a failed claim, never a pass.

A claim that fails drops the whole item it belongs to; nothing is reworded.

Claim types (all on python-chess, no engine):
  legal          {fen, move}                      the move can be played in the position
  captures       {fen, move, piece}               the move takes a piece of that type
  gives_check    {fen, move}
  attacked_after {fen, move, square}              after the move, the piece on square can be taken by the side to move
  loose_after    {fen, move, square}              ... and no piece of its own colour defends it
  line_gain      {fen, line, side, min_gain}      pushing the line, side's material (P1 N3 B3 R5 Q9) rises by >= min_gain
  attacked_now   {fen, square}                    the piece on square can be taken now
  in_check       {fen}                            the side to move is in check
  line_legal     {fen, line}                      every move of the line can be played in turn
  mate_in_two    {fen, move}                      after the move, every reply allows a mate in one (or it mates at once)
  mates          {fen, move}                      the move is checkmate
  attacks_two    {fen, move}                      after the move, the moved piece attacks 2+ enemy pieces (not pawns)
"""
import chess

VALUE = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3, chess.ROOK: 5, chess.QUEEN: 9, chess.KING: 0}
NAMES = {"pawn": chess.PAWN, "knight": chess.KNIGHT, "bishop": chess.BISHOP, "rook": chess.ROOK,
         "queen": chess.QUEEN, "king": chess.KING}


def _move(board, m):
    m = str(m).split()[0]
    try:
        return board.parse_san(m)
    except ValueError:
        mv = chess.Move.from_uci(m)
        if mv not in board.legal_moves:
            raise ValueError(f"illegal {m}")
        return mv


def _has_mate_in_one(board):
    for m in list(board.legal_moves):
        board.push(m)
        mate = board.is_checkmate()
        board.pop()
        if mate:
            return True
    return False


def material(board, colour):
    return sum(VALUE[p.piece_type] for p in board.piece_map().values() if p.color == colour)


def check(c):
    """(ok, detail). Any exception is a failed claim."""
    try:
        b = chess.Board(c["fen"])
        t = c["type"]
        if t == "line_gain":
            side = chess.WHITE if c["side"] == "white" else chess.BLACK
            before = material(b, side) - material(b, not side)
            for m in c["line"]:
                b.push(_move(b, m))
            gain = material(b, side) - material(b, not side) - before
            return gain >= c["min_gain"], f"{c['side']} material {gain:+d} after {' '.join(c['line'])}"
        if t == "attacked_now":
            sq = chess.parse_square(c["square"])
            piece = b.piece_at(sq)
            hit = piece is not None and bool(b.attackers(not piece.color, sq))
            return hit, f"{c['square']} attacked={hit}"
        if t == "in_check":
            return b.is_check(), f"check={b.is_check()}"
        if t == "line_legal":
            for m in c["line"]:
                b.push(_move(b, m))
            return True, f"{' '.join(c['line'])} legal"
        mv = _move(b, c["move"])
        if t == "attacks_two":
            b.push(mv)
            mover = not b.turn
            hits = [s for s in b.attacks(mv.to_square)
                    if (pc := b.piece_at(s)) and pc.color != mover and pc.piece_type != chess.PAWN]
            names = [chess.piece_name(b.piece_at(s).piece_type) for s in hits]
            ok = len(hits) >= 2 and all(t in names for t in c.get("targets") or [])
            return ok, f"{c['move']} attacks {', '.join(names) or 'nothing'}"
        if t == "mate_in_two":
            b.push(mv)
            if b.is_checkmate():
                return True, f"{c['move']} mates at once"
            replies = list(b.legal_moves)
            for r in replies:
                b.push(r)
                mate = _has_mate_in_one(b)
                b.pop()
                if not mate:
                    return False, f"{c['move']}: reply {r.uci()} has no mate in one after it"
            return bool(replies), f"{c['move']}: all {len(replies)} replies allow mate in one"
        if t == "mates":
            b.push(mv)
            return b.is_checkmate(), f"{c['move']} mate={b.is_checkmate()}"
        if t == "legal":
            return True, f"{c['move']} legal"
        if t == "captures":
            victim = b.piece_at(mv.to_square)
            if b.is_en_passant(mv):
                victim = chess.Piece(chess.PAWN, not b.turn)
            ok = victim is not None and victim.piece_type == NAMES[c["piece"]]
            return ok, f"{c['move']} takes {chess.piece_name(victim.piece_type) if victim else 'nothing'}"
        if t == "gives_check":
            return b.gives_check(mv), f"{c['move']} check={b.gives_check(mv)}"
        if t in ("attacked_after", "loose_after"):
            b.push(mv)
            sq = chess.parse_square(c["square"])
            piece = b.piece_at(sq)
            if piece is None:
                return False, f"no piece on {c['square']}"
            hit = bool(b.attackers(not piece.color, sq))
            if t == "attacked_after":
                return hit, f"{c['square']} attacked={hit}"
            guarded = bool(b.attackers(piece.color, sq))
            return hit and not guarded, f"{c['square']} attacked={hit} defended={guarded}"
        return False, f"unknown claim type {t}"
    except Exception as e:  # noqa: BLE001 - a claim we cannot check is a failed claim
        return False, f"error: {e}"
