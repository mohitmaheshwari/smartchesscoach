"""Is the piece a Watch script names the piece on the board?

Second held-out check, 20 Dec (WATCH\\luna_rating.md). Three shown stops were false in two ways:

  "dxe5 attacked your knight, and fxe5 won it"
        dxe5 attacked the knight on f6; fxe5 took the other knight, on e5.
  "You give a pawn and a rook, and your opponent gets nothing back"
        the opponent is the one who took them. It is the student who gets nothing back.

Every attack and every capture a script claims for a named move is replayed here with python-chess:
the move must attack, or take, a piece of that side and kind (on that square, when one is said), and
when one sentence says a move attacked a piece and another move won it, it must be the same piece.

`say_who_gets_nothing` puts the second sentence right instead of holding a good lesson for it.
"""
from __future__ import annotations

import re
from typing import Any, Dict, Iterator, List, Optional, Set, Tuple

import chess

from services.defensive_move_puzzle_proof import static_exchange_value

SAN = r"(?:O-O-O|O-O|[KQRBN][a-h]?[1-8]?x?[a-h][1-8]|[a-h]x[a-h][1-8](?:=[QRBN])?|[a-h][1-8](?:=[QRBN])?)[+#]?"
SAN_RE = re.compile(r"\b" + SAN)
_PTYPE = {"pawn": chess.PAWN, "knight": chess.KNIGHT, "bishop": chess.BISHOP, "rook": chess.ROOK,
          "queen": chess.QUEEN, "king": chess.KING}
_PIECE = r"(pawn|knight|bishop|rook|queen|king)"
_OWNED = re.compile(r"\b(your|their|your opponent's)\s+(?:(?:free|loose|last|other|own|unprotected)\s+)?" + _PIECE
                    + r"\b(?!\s+(?:move|ending|endgame))(?:\s+on\s+([a-h][1-8]))?", re.I)
_AUX = r"(?:,?\s+(?:would|could|will|can|then|also|later|now|just|have|has|had))*"
_ATTACK = r"(?:attack|attacks|attacked|attacking|hit|hits|hitting)"
_TAKE = (r"(?:take|takes|took|taken|taking|capture|captures|captured|capturing|win|wins|won|winning)")
_VERB_ENDS = re.compile(r"(?:^|\s)(?:(" + _ATTACK + r")|(" + _TAKE + r"))\s+$", re.I)
_TAKES_IT = re.compile(r"^" + _AUX + r",?\s+" + _TAKE + r"\s+(?:it|that\s+" + _PIECE
                       + r")\b(?!\s+(?:back|with))", re.I)
# The verb belongs to the move unless somebody or something else acts first: "Nc5, taking their pawn
# and attacking their rook" is Nc5; "Nc5, where it would attack" and "Bd4 was a mistake: your
# opponent would take ..." are not.
_OTHER_SUBJECT = re.compile(r"\b(?:you|they|opponent|where|when|while|before|after|ready|it|so|if|because|"
                            r"which|let|lets|them|the\s+" + _PIECE.replace("(", "(?:") + r"\s+that)\b|"
                            r"\b(?:your|their|the)\s+" + _PIECE.replace("(", "(?:") + r"\s+(?:would|could|will|can|then|taking|attacking|hitting|capturing|winning)\b|[:;]|\b[a-h][1-8]\b.*\bto\b", re.I)
_WITH = re.compile(r"^[^.,;:]{0,14}?\bwith\s+(" + SAN + r")", re.I)
# "Bxh6 and Qxf8 would take their knight and rook" shares the pieces out; "instead of Ne5, attacking
# your rook" is about the other move.
_NOT_ITS_OWN = re.compile(r"(?:" + SAN + r",?\s+and|\binstead of|\brather than)\s+$")
_A_SQUARE = re.compile(r"\b(?:to|on|at|from|for|onto)\s+$", re.I)
# "getting ready to bring your knight to c5 to attack their queen on d3"
_PLAN = re.compile(r"\b(?:your|their|the)\s+" + _PIECE + r"\s+(?:could\s+|would\s+)?(?:come|comes|came|go|goes|ready to go)?"
                   r"\s*to\s+([a-h][1-8]),?\s+(?:to|and|where it (?:would|could|will))\s+" + _ATTACK + r"\s+$", re.I)
_WINS = re.compile(r"\b(?:win|wins|won|winning)\b", re.I)
_SENT = re.compile(r"[^.!?]+[.!?]?")

Ply = Tuple[chess.Board, chess.Move]


def _bare(san: str) -> str:
    return san.rstrip("+#")


def _viewer(stop: Dict[str, Any]) -> Optional[chess.Color]:
    try:
        side = chess.Board(stop["fen"]).turn
    except Exception:  # noqa: BLE001
        return None
    return side if stop.get("is_user") else (not side)


def _replay(fen: str, sans: List[str]) -> List[Ply]:
    b, out = chess.Board(fen), []
    for san in sans:
        try:
            mv = b.parse_san(san)
        except ValueError:
            break
        out.append((b.copy(stack=False), mv))
        b.push(mv)
    return out


def _named_lines(stop: Dict[str, Any]) -> List[Tuple[Set[str], List[Ply]]]:
    """(the boards it is shown on, its moves) for every line of the stop, the game's own included."""
    out = []
    for b in stop.get("branches") or []:
        names = {b.get("label"), *(b.get("also") or [])}
        if b.get("line_san"):
            out.append((names, _replay(stop["fen"], list(b["line_san"]))))
        real = list(b.get("game_line_san") or
                    ([b["san"], b["game_reply_san"]] if b.get("game_reply_san") else []))
        if real:
            out.append((names, _replay(stop["fen"], real)))
    if (stop.get("trap") or {}).get("line_san"):
        out.append(({"trap"}, _replay(stop["fen"], list(stop["trap"]["line_san"]))))
    return out


def _taken_square(board: chess.Board, mv: chess.Move) -> Optional[int]:
    if board.is_en_passant(mv):
        return chess.square(chess.square_file(mv.to_square), chess.square_rank(mv.from_square))
    return mv.to_square if board.is_capture(mv) else None


def _attacked(board: chess.Board, mv: chess.Move, owner: chess.Color, kind: int, sq: Optional[int]) -> Set[int]:
    """Squares of `owner`'s `kind` this move attacks: with the piece that moved, or by uncovering another."""
    after = board.copy(stack=False)
    after.push(mv)
    out = set()
    for t in after.pieces(kind, owner):
        if sq is not None and t != sq:
            continue
        now = {s for s in after.attackers(board.turn, t)}
        before = {s for s in board.attackers(board.turn, t)}
        if mv.to_square in now or now - before:
            out.add(t)
    return out


def _moved(squares: Set[int], plies: List[Ply]) -> Set[int]:
    """Where the pieces on `squares` stand after `plies`; one that is taken is gone."""
    out = set(squares)
    for board, mv in plies:
        gone = _taken_square(board, mv)
        out.discard(gone)
        if mv.from_square in out:
            out.discard(mv.from_square)
            out.add(mv.to_square)
    return out


def _claims(sent: str, said: Optional["re.Match"] = None) -> Iterator[Dict[str, Any]]:
    """What the sentence says its moves attack and take:
    {"at", "san", "does": "attack"|"take", "win", "piece", "owner": "your"|"their", "sq"}, and for a
    plan "from" (the piece) and "to" (its square) instead of "san". `said`: the piece the sentence
    before spoke of last, for "Then fxe5 takes it"."""
    moves = [m for m in SAN_RE.finditer(sent)
             if not (re.fullmatch(r"[a-h][1-8]", m.group(0)) and _A_SQUARE.search(sent[:m.start()]))]
    owned = list(_OWNED.finditer(sent))
    for o in owned:
        verb = _VERB_ENDS.search(sent[:o.start()])
        if not verb:
            continue
        c = {"does": "attack" if verb.group(1) else "take", "win": bool(_WINS.search(verb.group(0))),
             "piece": o.group(2).lower(), "sq": chess.parse_square(o.group(3)) if o.group(3) else None,
             "owner": "your" if o.group(1).lower() == "your" else "their"}
        plan = _PLAN.search(sent[:o.start()])
        if plan:
            yield {**c, "at": o.start(), "san": None, "from": plan.group(1).lower(),
                   "to": chess.parse_square(plan.group(2))}
            continue
        after = _WITH.match(sent[o.end():])
        if after:
            yield {**c, "at": o.start(), "san": after.group(1)}
            continue
        m = next((m for m in reversed(moves) if m.end() <= o.start()), None)
        if m is None or _NOT_ITS_OWN.search(sent[:m.start()]):
            continue
        if not _OTHER_SUBJECT.search(sent[m.end():o.start()]):
            yield {**c, "at": m.start(), "san": m.group(0)}
    for m in moves:
        it = _TAKES_IT.match(sent[m.end():])
        before = [o for o in [said] if o] + [o for o in owned if o.end() <= m.start()]
        if it and before and (not it.group(1) or it.group(1).lower() == before[-1].group(2).lower()):
            yield {"it": True, "at": m.start(), "san": m.group(0), "does": "take", "win": bool(_WINS.search(it.group(0))),
                   "piece": before[-1].group(2).lower(), "sq": None,
                   "owner": "your" if before[-1].group(1).lower() == "your" else "their"}


def _plan_is_true(lines: List[List[Ply]], c: Dict[str, Any], owner: chess.Color) -> bool:
    """Somewhere in the lines, that piece on that square would attack the piece it is said to attack."""
    for line in lines:
        for n, (board, mv) in enumerate(line):
            after = board.copy(stack=False)
            after.push(mv)
            for b in ([board, after] if n == 0 else [after]):
                b = b.copy(stack=False)
                b.set_piece_at(c["to"], chess.Piece(_PTYPE[c["from"]], not owner))
                if any(b.piece_type_at(t) == _PTYPE[c["piece"]] and b.color_at(t) == owner and c["sq"] in (None, t)
                       for t in b.attacks(c["to"])):
                    return True
    return False


def _true_in(line: List[Ply], c: Dict[str, Any], owner: chess.Color) -> Optional[bool]:
    """Does the line bear the claim out, wherever it has that move? None when it never has it."""
    seen = False
    for i, (board, mv) in enumerate(line):
        if _bare(board.san(mv)) != _bare(c["san"]):
            continue
        seen = True
        kind = _PTYPE[c["piece"]]
        if board.turn == owner:
            continue                                  # nobody attacks or takes his own piece
        if c["does"] == "attack":
            if _attacked(board, mv, owner, kind, c["sq"]):
                return True
            continue
        for later, (b2, m2) in enumerate(line[i:]):
            t = _taken_square(b2, m2)
            if t is not None and b2.turn != owner and b2.piece_type_at(t) == kind and c["sq"] in (None, t):
                return True
            if not c["win"]:
                break                                 # "takes" is this move; "wins" may land a little later
    return False if seen else None


def _same_piece(line: List[Ply], a: Dict[str, Any], t: Dict[str, Any], owner: chess.Color) -> Optional[bool]:
    """In this line, is a piece `a` attacked the one `t` takes? None when the line has not both moves."""
    seen = False
    for i, (board, mv) in enumerate(line):
        if _bare(board.san(mv)) != _bare(a["san"]) or board.turn == owner:
            continue
        hit = _attacked(board, mv, owner, _PTYPE[a["piece"]], a["sq"])
        for j in range(i + 1, len(line)):
            b2, m2 = line[j]
            if _bare(b2.san(m2)) != _bare(t["san"]) or b2.turn == owner:
                continue
            seen = True
            if _taken_square(b2, m2) in _moved(hit, line[i + 1:j]):
                return True
    return False if seen else None


def piece_problems(ans: Dict[str, Any], stop: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Attacks and captures the board does not have, or that are about two different pieces."""
    viewer = _viewer(stop)
    if viewer is None:
        return []
    out: List[Dict[str, Any]] = []
    lines = [plies for _, plies in _named_lines(stop)]
    beats = ans.get("beats") or []
    for where, text in [(i, b.get("say", "")) for i, b in enumerate(beats)] + [("remember", ans.get("remember", ""))]:
        attacks: List[Dict[str, Any]] = []
        said = None
        for sent in _SENT.findall(text or ""):
            claims, said_before = sorted(_claims(sent, said), key=lambda c: c["at"]), len(attacks)
            said = next(iter(reversed(list(_OWNED.finditer(sent)))), said)
            for c in claims:
                owner = viewer if c["owner"] == "your" else (not viewer)
                if c["san"] is None:
                    verdicts = [_plan_is_true(lines, c, owner)]
                else:
                    verdicts = [v for v in (_true_in(p, c, owner) for p in lines) if v is not None]
                name = f"{c['owner']} {c['piece']}" + (f" on {chess.square_name(c['sq'])}" if c["sq"] is not None else "")
                if verdicts and not any(verdicts):
                    out.append({"beat": where, "check": "not_that_piece",
                                "detail": f"{c['san'] or 'the ' + c['from'] + ' on ' + chess.square_name(c['to'])} "
                                          f"does not {c['does']} {name} in any line here"})
                    continue
                if c["san"] is None:
                    continue
                if c["does"] == "attack":
                    attacks.append(c)
                    continue
                # "Qxa7, attacking their pawn on c5. Later Qxe7 took their pawn" is two pawns and says so;
                # "attacked your knight, and fxe5 won it" says one.
                linked = attacks if c.get("it") else attacks[said_before:]
                prior = next((a for a in reversed(linked) if a["piece"] == c["piece"] and a["owner"] == c["owner"]), None)
                if prior is None or (c["sq"] is not None and prior["sq"] is not None):
                    continue                          # both squares are said, so the student can tell them apart
                same = [v for v in (_same_piece(p, prior, c, owner) for p in lines) if v is not None]
                if same and not any(same):
                    out.append({"beat": where, "check": "attacked_one_took_another",
                                "detail": f"the {c['piece']} {prior['san']} attacks is not the {c['piece']} "
                                          f"{c['san']} takes: name the piece that is really taken, and its square"})
    return out


# --- who gets nothing back -----------------------------------------------------------------------

_SIDE = r"(you|they|your opponent)"
_NOTHING = re.compile(r"\b" + _SIDE + r"\b((?:(?!\b(?:you|they|your opponent)\b)[^.])*?)\b(get|gets|got)\s+nothing\s+"
                      r"(back|in return)\b", re.I)
# "You give a rook, and your opponent gets nothing back"
_SWAP = re.compile(r"\b(?P<giver>you|they|your opponent)\b(?P<gave>(?:(?!\b(?:you|they|your opponent)\b)[^.;])*?"
                   r"\b(?:give|gives|gave|given|lose|loses|lost)\b(?:(?!\b(?:you|they|your opponent)\b)[^.;])*?)"
                   r",?\s+(?:and|while|but)\s+(?P<other>you|they|your opponent)\b(?:\s+(?:would|will|could))?\s+"
                   r"(?P<verb>get|gets|got)\s+nothing\s+(?P<back>back|in return)\b", re.I)


def _losses(line: List[Ply], color: chess.Color) -> int:
    return sum(1 for b, m in line if b.turn != color and _taken_square(b, m) is not None)


def _lines_for(stop: Dict[str, Any], board: Optional[str], sent: str) -> List[List[Ply]]:
    """The lines a sentence can be about: its beat's board first, then any line with a move it names."""
    every = _named_lines(stop)
    named = {_bare(m.group(0)) for m in SAN_RE.finditer(sent)}
    mine = [p for names, p in every if board in names]
    if mine:
        return mine
    return [p for _, p in every if named & {_bare(b.san(m)) for b, m in p}] or [p for _, p in every]


def _got_nothing(lines: List[List[Ply]], color: chess.Color) -> bool:
    """Some line has that side losing a piece or a pawn and taking nothing."""
    return any(_losses(p, color) and not _losses(p, not color) for p in lines)


def _side_color(word: str, viewer: chess.Color) -> chess.Color:
    return viewer if word.lower() == "you" else (not viewer)


def _each(ans: Dict[str, Any]) -> List[Tuple[Any, Optional[str], str]]:
    return [(i, b.get("board"), b.get("say", "")) for i, b in enumerate(ans.get("beats") or [])] \
        + [("remember", None, ans.get("remember", "") or "")]


def _takes_straight_back(line: List[Ply], color: chess.Color) -> bool:
    """The line stops on a capture from `color`, and that side can take back on the same square
    without losing by it: "gets nothing back" is said one move too early."""
    if not line:
        return False
    board, last = line[-1]
    if board.turn == color or not board.is_capture(last):
        return False
    end = board.copy(stack=False)
    end.push(last)
    return any(m.to_square == last.to_square and static_exchange_value(end, m) >= 0 for m in end.legal_moves)


def nothing_back_problems(ans: Dict[str, Any], stop: Dict[str, Any]) -> List[Dict[str, Any]]:
    """"Your opponent gets nothing back" about the side that did the taking. Never true, whoever's
    move the line is (until 20 Dec it was let through about the student's own losing move)."""
    viewer = _viewer(stop)
    out: List[Dict[str, Any]] = []
    if viewer is None:
        return out
    for where, board, text in _each(ans):
        for sent in _SENT.findall(text):
            for m in _NOTHING.finditer(sent):
                color = _side_color(m.group(1), viewer)
                lines = _lines_for(stop, board, sent)
                true = [p for p in lines if _got_nothing([p], color)]
                # Lessons saved before 20 Dec 2026: the line could stop inside a trade (lines.trade_left).
                # A line made since then carries trade_done and has been played to its end.
                done = {tuple(b["line_san"]) for b in stop.get("branches") or [] if b.get("trade_done")}
                if true and all(tuple(b.san(mv) for b, mv in p) not in done
                                and _takes_straight_back(p, color) for p in true):
                    out.append({"beat": where, "check": "nothing_back_but_takes_back",
                                "detail": f"'{m.group(0)}', but that side can take back on the next move"})
                    continue
                if not true and any(_losses(p, not color) for p in lines):
                    out.append({"beat": where, "check": "nothing_back_but_took",
                                "detail": f"'{m.group(0)}', but that side takes a piece in this line: say that the "
                                          f"side who gave the piece gets nothing back"})
    return out


def _swap(text: str, stop: Dict[str, Any], board: Optional[str], viewer: chess.Color) -> str:
    def put_right(m: "re.Match") -> str:
        giver, other = m.group("giver").lower(), m.group("other").lower()
        if _side_color(giver, viewer) == _side_color(other, viewer):
            return m.group(0)
        sent = next(s for s in _SENT.finditer(text) if s.start() <= m.start() < s.end()).group(0)
        lines = _lines_for(stop, board, sent)
        if _got_nothing(lines, _side_color(other, viewer)) or not _got_nothing(lines, _side_color(giver, viewer)):
            return m.group(0)                         # true as it stands, or the swap would not be true either
        gave = m.group("gave")
        verb = ("get" if re.search(r"\b(?:would|could|will)\b", gave, re.I) else
                "got" if re.search(r"\b(?:gave|lost)\b", gave, re.I) else
                "gets" if re.search(r"\b(?:gives|loses)\b", gave, re.I) else "get")
        return f"{m.group('giver')}{m.group('gave')} and {verb} nothing {m.group('back')}"
    return _SWAP.sub(put_right, text)


def say_who_gets_nothing(ans: Dict[str, Any], stop: Dict[str, Any]) -> Dict[str, Any]:
    """"You give a rook, and your opponent gets nothing back" -> "You give a rook and get nothing back",
    when the line shows that it is the giver who gets nothing."""
    viewer = _viewer(stop)
    if viewer is None:
        return ans
    out = dict(ans)
    if ans.get("beats"):
        out["beats"] = [{**b, "say": _swap(b.get("say", ""), stop, b.get("board"), viewer)} for b in ans["beats"]]
    if ans.get("remember"):
        out["remember"] = _swap(ans["remember"], stop, None, viewer)
    return out
