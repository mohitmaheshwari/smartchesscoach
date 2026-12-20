"""Why each move of a line is played, proved on the board (scope section 15).

Mohit, 2026-12-09: "it just tells the line, but coach commentary should also tell why the
line suggests something ... c3, it suggests a6, their best move, but what a6 achieves for
them, that kind of relative why".

Every reason here is a board fact about the position before and after the move, never a
guess: a mate it threatens, a piece it attacks that cannot simply stay, a pin, a piece it
takes out of attack or protects, a next move it makes safe (named only when the line
itself answers it or plays it), a rook on an open file, a knight on an outpost, castling, a piece's first move,
check. A move with none of these gets no reason: silence beats an invented plan.

A next move a reason looks ahead to is said as a piece going to a square ("push the pawn
to b5"), never as a move name, so the voice never lands a later move of the line early
(scope section 11) and the words never name a move the line does not play.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence

import chess

VALUE = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3, chess.ROOK: 5, chess.QUEEN: 9, chess.KING: 100}
NAME = {chess.PAWN: "pawn", chess.KNIGHT: "knight", chess.BISHOP: "bishop", chess.ROOK: "rook",
        chess.QUEEN: "queen", chess.KING: "king"}
HOME = {chess.WHITE: {chess.B1, chess.G1, chess.C1, chess.F1}, chess.BLACK: {chess.B8, chess.G8, chess.C8, chess.F8}}


def _real_attackers(b: chess.Board, color: chess.Color, sq: int) -> List[int]:
    """Pieces of `color` that could take on `sq`: a piece pinned to its king only along
    the pin, a king only onto an unguarded square. Whose turn it is, or a check, does not
    matter: this is what is attacked, not what is legal right now."""
    out = []
    for a in b.attackers(color, sq):
        if b.piece_type_at(a) == chess.KING:
            if not b.attackers(not color, sq):
                out.append(a)
        elif not b.is_pinned(color, a) or (b.pin(color, a) & chess.BB_SQUARES[sq]):
            out.append(a)
    return out


def in_danger(b: chess.Board, sq: int) -> bool:
    """The piece on `sq` can be taken for less than it is worth: by a cheaper piece, or
    for free when nothing guards it. Kings are never "in danger" here (that is check)."""
    p = b.piece_at(sq)
    if p is None or p.piece_type == chess.KING:
        return False
    att = _real_attackers(b, not p.color, sq)
    if not att:
        return False
    if any(VALUE[b.piece_at(a).piece_type] < VALUE[p.piece_type] for a in att):
        return True
    return not b.attackers(p.color, sq)


def _owner(color: chess.Color, user: chess.Color) -> str:
    return "your" if color == user else "their"


def _piece_on(b: chess.Board, sq: int, user: chess.Color) -> str:
    p = b.piece_at(sq)
    return f"{_owner(p.color, user)} {NAME[p.piece_type]} on {chess.square_name(sq)}"


def _go(b: chess.Board, mv: chess.Move) -> str:
    """A next move said as a piece going to a square: never a move name."""
    p = b.piece_at(mv.from_square)
    verb = "push the pawn" if p.piece_type == chess.PAWN else f"bring the {NAME[p.piece_type]}"
    return f"{verb} to {chess.square_name(mv.to_square)}"


def _null(b: chess.Board) -> Optional[chess.Board]:
    """The same position with the side that just moved to move again, if that is a legal position."""
    if b.is_check():
        return None
    t = b.copy(stack=False)
    t.push(chess.Move.null())
    return t


def _mate_in_one(b: chess.Board) -> Optional[chess.Move]:
    for m in b.legal_moves:
        b.push(m)
        mate = b.is_checkmate()
        b.pop()
        if mate:
            return m
    return None


def _pins(after: chess.Board, sq: int) -> List[Dict[str, int]]:
    """Pieces the slider on `sq` pins: an enemy piece with its king, or a bigger piece, behind it."""
    p = after.piece_at(sq)
    if p is None or p.piece_type not in (chess.BISHOP, chess.ROOK, chess.QUEEN):
        return []
    dirs = []
    if p.piece_type in (chess.ROOK, chess.QUEEN):
        dirs += [(0, 1), (0, -1), (1, 0), (-1, 0)]
    if p.piece_type in (chess.BISHOP, chess.QUEEN):
        dirs += [(1, 1), (1, -1), (-1, 1), (-1, -1)]
    out = []
    for df, dr in dirs:
        f, r = chess.square_file(sq), chess.square_rank(sq)
        seen = []
        while True:
            f, r = f + df, r + dr
            if not (0 <= f < 8 and 0 <= r < 8):
                break
            s = chess.square(f, r)
            q = after.piece_at(s)
            if q is None:
                continue
            seen.append((s, q))
            if len(seen) == 2:
                break
        if len(seen) == 2:
            (s1, front), (s2, back) = seen
            # A pin that costs something: to the king, or to a piece worth more than the
            # pinner, or to one nothing guards.
            if (front.color != p.color and back.color != p.color and front.piece_type != chess.KING
                    and VALUE[back.piece_type] > VALUE[front.piece_type]
                    and (back.piece_type == chess.KING or VALUE[back.piece_type] > VALUE[p.piece_type]
                         or not after.attackers(back.color, s2))):
                out.append({"front": s1, "back": s2})
    return out


def _prepares(before: chess.Board, after: chess.Board, side: chess.Color, rest: Sequence[chess.Move]
              ) -> Optional[Dict[str, Any]]:
    """A quiet next move this move makes safe, that would then attack a piece that cannot
    simply stay. Said only when the line answers it: the attacked piece moves on the
    other side's next move, or the side plays that next move later in the line."""
    nb = _null(after)
    if nb is None:
        return None
    own_later = {m for k, m in enumerate(rest) if k % 2 == 1}
    their_from = {m.from_square for k, m in enumerate(rest) if k % 2 == 0}
    best = None
    safe_before = set()
    for f0 in before.legal_moves:
        if before.is_capture(f0) or f0.promotion:
            continue
        r0 = before.copy(stack=False)
        r0.push(f0)
        if not in_danger(r0, f0.to_square):
            safe_before.add((before.piece_type_at(f0.from_square), f0.to_square))
    for f in nb.legal_moves:
        if nb.is_capture(f) or f.promotion:
            continue
        r = nb.copy(stack=False)
        r.push(f)
        if in_danger(r, f.to_square):
            continue
        targets = []
        for t in r.attacks(f.to_square):
            q = r.piece_at(t)
            if q is None or q.color == side or q.piece_type == chess.KING:
                continue
            if in_danger(r, t):
                targets.append(t)
        if not targets:
            continue
        # New: before this move no piece of that kind could already go there safely.
        if (nb.piece_type_at(f.from_square), f.to_square) in safe_before:
            continue
        # The line itself answers it: the side plays it later, or the other side moves the piece away.
        answered = f in own_later or bool(their_from & set(targets))
        if not answered:
            continue
        t = max(targets, key=lambda s: VALUE[r.piece_at(s).piece_type])
        cand = {"move": f, "target": t, "value": VALUE[r.piece_at(t).piece_type], "board": nb}
        if best is None or cand["value"] > best["value"]:
            best = cand
    return best


def _outpost(before: chess.Board, mv: chess.Move) -> bool:
    """A knight posted where no enemy pawn can ever chase it, held by its own pawn.

    Both checks must agree: the outpost detector graded CAPTION (detector_quality.py,
    concept_knight_outpost: 94 of 94 fires board-checked), and the board check of the
    very words said (caption_concept_sentences.p_knight_outpost). Step 6, F3."""
    piece = before.piece_at(mv.from_square)
    if piece is None or piece.piece_type != chess.KNIGHT:
        return False
    # Files c to f only: the claim verifier's outpost (narrator_claim_verifier._move_is_outpost)
    # says a rim knight is no outpost, and the words must pass it.
    if not 2 <= chess.square_file(mv.to_square) <= 5:
        return False
    try:
        from services.caption_concept_sentences import p_knight_outpost
        from services.decryption_voice.middlegame_patterns import detect_middlegame_pattern

        hit = detect_middlegame_pattern(before, mv, piece, before.fullmove_number, True)
        return bool(hit and hit.get("name") == "knight_outpost") and p_knight_outpost(before, mv, piece.color)
    except Exception:          # noqa: BLE001 - a check that cannot run proves nothing
        return False


SLIDERS = (chess.BISHOP, chess.ROOK, chess.QUEEN)


def attacks_the_guard(before: chess.Board, after: chess.Board, mv: chess.Move) -> Optional[Dict[str, int]]:
    """Does `mv` attack the ONLY guard of a piece that the same move uncovers a line onto?

    Mohit's Watch stop, 18 Dec (S01 move 11): after 11.Nxe5 Nh5 the knight on f6 had
    been blocking Black's bishop on g7. Moving it put that bishop onto White's knight on
    e5, whose only guard was the bishop on f4, and the knight on h5 attacks that bishop.
    Watch said only "attacking your bishop on f4". Every fact here is read off the
    board: the slider was blocked by the moved piece before and sees the target now, the
    target has exactly one guard, and the moved piece attacks that guard.
    Returns {"guard", "target", "slider"} squares, or None."""
    side = before.turn
    reach = after.attacks(mv.to_square)
    for target, q in sorted(after.piece_map().items(), key=lambda kv: -VALUE[kv[1].piece_type]):
        if q.color == side or q.piece_type in (chess.KING, chess.PAWN):
            continue
        guards = list(after.attackers(not side, target))
        if len(guards) != 1 or guards[0] not in reach or after.piece_type_at(guards[0]) == chess.KING:
            continue
        # The lesson is the guard, so the guarded piece must matter as much: when the
        # guard is the bigger piece (a queen guarding a bishop), attacking it is simply
        # attacking the queen, and the move's own words already say that. Measured on
        # the cohort's Watch stops, 18 Dec: 30 fires without this rule, most of them a
        # queen or rook hit while guarding a pawn.
        if VALUE[q.piece_type] < VALUE[after.piece_type_at(guards[0])]:
            continue
        for s in after.attackers(side, target):
            p = after.piece_at(s)
            if (s != mv.to_square and p.piece_type in SLIDERS and before.piece_at(s) == p
                    and target not in before.attacks(s)
                    and chess.BB_SQUARES[mv.from_square] & chess.between(s, target)):
                return {"guard": guards[0], "target": target, "slider": s}
    return None


def move_purpose(before: chess.Board, mv: chess.Move, user: chess.Color, rest: Sequence[chess.Move] = (),
                 prev_prep: Optional[Dict[str, Any]] = None) -> Optional[Dict[str, Any]]:
    """The one reason move `mv` is played in `before`, said for the viewer (`user`'s side
    is "your"), or None. rest: the line's moves after this one. prev_prep: the reason of
    the move before, when it was getting ready to hit something."""
    side = before.turn
    after = before.copy(stack=False)
    after.push(mv)
    me = _owner(side, user)
    moved = after.piece_at(mv.to_square)

    if after.is_checkmate():
        return None                                  # the line's own words say checkmate
    nb = _null(after)
    if nb is not None and _mate_in_one(before) is None:
        m = _mate_in_one(nb)
        # The move makes the threat: the moved piece mates, or it stepped off the mating line.
        # A threat that stood before is not this move's reason (2026-12-09, 48317aec: Ke7,
        # Kd6 and Rxd8 were each "threatening checkmate on f1").
        if m is not None and not (m.from_square == mv.to_square
                                  or chess.BB_SQUARES[mv.from_square] & chess.between(m.from_square, m.to_square)):
            m = None
        if m is not None:
            return {"kind": "threatens_mate", "text": f"threatening checkmate on {chess.square_name(m.to_square)}",
                    "square": chess.square_name(m.to_square)}

    # A piece of the other side that this move leaves in danger, while the moved piece is safe.
    exposes = None
    if not in_danger(after, mv.to_square):
        hit = [sq for sq, q in after.piece_map().items()
               if q.color != side and q.piece_type != chess.KING and in_danger(after, sq)
               and not (before.piece_at(sq) == q and in_danger(before, sq))]
        if hit:
            hit.sort(key=lambda s: -VALUE[after.piece_at(s).piece_type])
            direct = [s for s in hit if s in after.attacks(mv.to_square)]
            guard = attacks_the_guard(before, after, mv)
            if guard and guard["guard"] in direct:
                slider = after.piece_at(guard["slider"])
                return {"kind": "attacks_the_guard",
                        # "now on": the guarded piece often reaches its square only in the
                        # line (S01: the knight that took on e5), and the writer drops the
                        # square from "<piece> on <square>" then, leaving "your knight" with
                        # two knights on the board (writer._keep_square).
                        "text": (f"attacking {_piece_on(after, guard['guard'], user)}, the only guard of "
                                 f"{_owner(after.color_at(guard['target']), user)} "
                                 f"{NAME[after.piece_type_at(guard['target'])]} now on "
                                 f"{chess.square_name(guard['target'])}, and opening "
                                 f"{_owner(slider.color, user)} {NAME[slider.piece_type]} on "
                                 f"{chess.square_name(guard['slider'])} onto that "
                                 f"{NAME[after.piece_type_at(guard['target'])]}"),
                        "squares": [chess.square_name(guard["guard"]), chess.square_name(guard["target"])]}
            if direct:
                text = "attacking " + " and ".join(_piece_on(after, s, user) for s in direct[:2])
                return {"kind": "attacks", "text": text, "squares": [chess.square_name(s) for s in direct[:2]]}
            # The danger comes from another piece: the move opened its line, or cut a guard.
            # Said after a piece's own escape (below): a retreat is first a retreat.
            exposes = {"kind": "exposes", "text": f"so {_piece_on(after, hit[0], user)} can now be taken",
                       "squares": [chess.square_name(hit[0])]}
        if after.is_check():
            return {"kind": "check", "text": "giving check"}
        pins = _pins(after, mv.to_square)
        if pins:
            p = pins[0]
            back = after.piece_at(p["back"])
            return {"kind": "pins", "text": f"pinning {_piece_on(after, p['front'], user)} to "
                                            f"{_owner(back.color, user)} {NAME[back.piece_type]}",
                    "squares": [chess.square_name(p["front"])]}

    # Running from an attack, or from a next move that was getting ready to hit this piece.
    if moved is not None and not in_danger(after, mv.to_square):
        if prev_prep and prev_prep.get("target") == mv.from_square:
            return {"kind": "steps_away", "text": f"moving {me} {NAME[moved.piece_type]} away before "
                                                  f"{prev_prep['go_short']} and hits it"}
        if in_danger(before, mv.from_square) and moved.piece_type != chess.KING:
            took = before.piece_at(mv.to_square) if before.is_capture(mv) else None
            if took is not None and mv.to_square in _real_attackers(before, not side, mv.from_square):
                # Taking with the attacked piece itself: out of attack and the attacker
                # gone in one move (S01 move 11, Bxe5: the pawn on e5 hit the bishop).
                return {"kind": "escapes", "text": f"moving {me} {NAME[moved.piece_type]} out of attack "
                                                   f"by taking the {NAME[took.piece_type]} that attacked it"}
            return {"kind": "escapes", "text": f"moving {me} {NAME[moved.piece_type]} out of attack"}
    if exposes:
        return exposes

    # Protecting another piece that was in danger.
    for sq, q in sorted(after.piece_map().items(), key=lambda kv: -VALUE[kv[1].piece_type]):
        if q.color != side or sq == mv.to_square or q.piece_type == chess.KING:
            continue
        if before.piece_at(sq) == q and in_danger(before, sq) and not in_danger(after, sq):
            if _real_attackers(after, not side, sq):
                text = f"protecting {_piece_on(after, sq, user)}"
            elif mv.to_square in _real_attackers(before, not side, sq):
                text = f"so {_piece_on(after, sq, user)} is safe again"
            else:
                text = f"blocking the attack on {_piece_on(after, sq, user)}"
            return {"kind": "protects", "text": text}

    prep = _prepares(before, after, side, rest)
    if prep is not None:
        nb2 = prep["board"]
        go = _go(nb2, prep["move"])
        return {"kind": "prepares", "text": f"getting ready to {go}, where it would attack "
                                            f"{_piece_on(nb2, prep['target'], user)}",
                "target": prep["target"], "go_short": _go_short(nb2, prep["move"]),
                "follow_up": nb2.san(prep["move"]), "follow_uci": prep["move"].uci()}

    if before.is_castling(mv):
        return {"kind": "castles", "text": f"getting {me} king safe"}
    if after.is_check():
        return {"kind": "check", "text": "giving check"}
    if moved is not None and not in_danger(after, mv.to_square) and _outpost(before, mv):
        # "to d5", never "your knight on d5": the writer drops the square from "<piece> on
        # <square>" when the piece is not there at the stop (writer._keep_square).
        return {"kind": "outpost", "text": f"moving {me} knight to {chess.square_name(mv.to_square)}, "
                                           f"where no pawn can chase it away",
                "square": chess.square_name(mv.to_square)}
    if moved is not None and moved.piece_type == chess.ROOK and chess.square_file(mv.from_square) != chess.square_file(mv.to_square):
        f = chess.square_file(mv.to_square)
        if not any(after.piece_type_at(chess.square(f, r)) == chess.PAWN for r in range(8)):
            return {"kind": "open_file", "text": f"putting {me} rook on the open {chess.FILE_NAMES[f]}-file"}
    if (moved is not None and moved.piece_type in (chess.KNIGHT, chess.BISHOP) and mv.from_square in HOME[side]
            and not before.is_capture(mv)):
        return {"kind": "develops", "text": f"bringing {me} {NAME[moved.piece_type]} into the game"}
    return None


def _go_short(b: chess.Board, mv: chess.Move) -> str:
    p = b.piece_at(mv.from_square)
    who = "the pawn" if p.piece_type == chess.PAWN else f"the {NAME[p.piece_type]}"
    return f"{who} comes to {chess.square_name(mv.to_square)}"


def line_purposes(board: chess.Board, moves: Sequence[chess.Move], user: chess.Color) -> List[Optional[Dict[str, Any]]]:
    """The reason for each move of a line, in order (None where nothing is proved)."""
    b = board.copy()
    out: List[Optional[Dict[str, Any]]] = []
    prep = {chess.WHITE: None, chess.BLACK: None}     # each side's last "getting ready" reason
    for i, mv in enumerate(moves):
        if mv not in b.legal_moves:
            break
        side = b.turn
        try:
            p = move_purpose(b, mv, user, moves[i + 1:], prep[not side])
        except Exception:      # noqa: BLE001 - a reason that cannot be read is no reason
            p = None
        out.append(p)
        if p and p.get("kind") == "prepares":
            prep[side] = p
        if p and p.get("kind") == "steps_away":
            prep[not side] = None
        if prep[side] is not None and prep[side] is not p and prep[side].get("follow_uci") == mv.uci():
            prep[side] = None         # the move it got ready for is played: now it is a plain attack
        b.push(mv)
    return out


def line_purposes_san(fen: str, sans: Sequence[str], user: chess.Color) -> List[Optional[Dict[str, Any]]]:
    b = chess.Board(fen)
    moves = []
    t = b.copy()
    for s in sans:
        try:
            m = t.parse_san(s)
        except ValueError:
            break
        moves.append(m)
        t.push(m)
    return line_purposes(b, moves, user)
