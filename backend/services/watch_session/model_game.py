"""A master game for an opening objective, told the Watch way (scope section 16, T1 section 8).

Mohit's brief: "Select instructive model-game moments relevant to the opening and the
student's learning objective. Explain how the opening leads to a particular middlegame
plan. Do not simply recommend famous games without explaining their relevance."

The opening coach (e9, /api/openings/coach) gives the teaching position (the student to
move) and, for a repeated early decision, the move to learn. Here:

1. the masters database gives the master games that reached the position after that
   move; one the learning side did not lose is replayed from its PGN, and must pass
   through the exact teaching position and play the move;
2. the stops are that position, then at most two middlegame moments where the learning
   side's plan shows on the board (a pawn break, a pawn storm toward the other king,
   a move the section 15 reasons prove);
3. every sentence is built from board facts (section 15 reasons, captures, castling,
   pawn moves), with no model, so nothing in it can be made up; the plan sentence is
   a summary of what the learning side's pawns and king did in this game.

The session has the public Watch shape (view.public_session), so the Watch player plays
it unchanged. It is built once per (position, move, side) and shared by every student.
"""
from __future__ import annotations

import hashlib
import io
import re
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import chess
import chess.pgn

from services.watch_session.purpose import line_purposes

MASTERS_URL = "https://explorer.lichess.ovh/masters"
MASTERS_PGN_URL = "https://explorer.lichess.ovh/masters/pgn/{id}"
TOP_GAMES = 15            # the masters explorer's maximum
MIN_PLIES_AFTER = 24      # the game must go on at least this far after the teaching position
PLAN_WINDOW = 40          # plies after the teaching position where a plan moment is looked for
PLAN_STOPS = 2            # middlegame stops after the teaching position
LINE_PLIES = 6            # moves the board plays at each stop
GAP = 6                   # plies at least between two stops

Fetch = Callable[[str, Dict[str, Any]], Any]     # (url, params) -> json dict, or pgn text for the pgn url


def model_id(fen: str, move: Optional[str], color: str) -> str:
    key = f"{_pos_key(chess.Board(fen))}|{move or ''}|{color}"
    return "model:" + hashlib.sha1(key.encode()).hexdigest()[:16]


def _pos_key(b: chess.Board) -> str:
    """The position without the move counters (transpositions count)."""
    return " ".join(b.fen().split()[:4])


def _surname(name: str) -> str:
    name = (name or "").strip()
    return (name.split(",")[0] if "," in name else name.split(" ")[-1]).strip() or "The master"


def _score(g: Dict[str, Any], color: str) -> int:
    w = g.get("winner")
    return 2 if w == color else (1 if w is None else 0)


FAST = re.compile(r"blitz|bullet|armageddon|speed|titled arena|bughouse|960|chess9", re.I)


def _speed(event: str) -> int:
    """0 classical, 1 rapid, 2 fast (never used as a model game)."""
    if FAST.search(event or ""):
        return 2
    return 1 if re.search(r"rapid", event or "", re.I) else 0


# ---- words --------------------------------------------------------------------------

SIDE = {chess.WHITE: "White", chess.BLACK: "Black"}
_OWNER = re.compile(r"\b(your|their) (pawn|knight|bishop|rook|queen|king)")


def _sides(text: str, learner: chess.Color) -> str:
    """Section 15 reasons say "your"/"their"; in a master game the sides have names."""
    return _OWNER.sub(lambda m: f"{SIDE[learner] if m.group(1) == 'your' else SIDE[not learner]}'s {m.group(2)}", text)


NAME = {chess.PAWN: "pawn", chess.KNIGHT: "knight", chess.BISHOP: "bishop", chess.ROOK: "rook",
        chess.QUEEN: "queen", chess.KING: "king"}


def _move_sentences(board: chess.Board, moves: Sequence[chess.Move], learner: chess.Color,
                    first_by: Optional[str] = None, pawn_note: Optional[str] = None) -> List[str]:
    """One sentence per move: who plays it, what it takes, and its proved reason."""
    b = board.copy()
    why = line_purposes(board, list(moves), learner)
    out = []
    for i, mv in enumerate(moves):
        if mv not in b.legal_moves:
            break
        who = first_by if (i == 0 and first_by) else SIDE[b.turn]
        san = b.san(mv)
        s = f"{who} plays {san}" if i else f"{who} played {san}"
        cap = b.piece_at(mv.to_square) if b.is_capture(mv) else None
        if b.is_en_passant(mv):
            cap = chess.Piece(chess.PAWN, not b.turn)
        if cap:
            s += f", taking {SIDE[cap.color]}'s {NAME[cap.piece_type]}"
        b.push(mv)
        if b.is_checkmate():
            s += ", and it is checkmate"
        elif i < len(why) and why[i]:
            s += f", {_sides(why[i]['text'], learner)}"
        elif i == 0 and pawn_note:
            s += f", {pawn_note}"
        out.append(s + ".")
    return out


def _pawn_note(board: chess.Board, mv: chess.Move, facts: Dict[str, Any], learner: chess.Color) -> Optional[str]:
    """For a plan stop's pawn move with no other reason: the break or the storm it is, from the board."""
    p = board.piece_at(mv.from_square)
    if p is None or p.piece_type != chess.PAWN or board.is_capture(mv):
        return None
    after = board.copy(stack=False)
    after.push(mv)
    hit = [t for t in after.attacks(mv.to_square) if after.piece_at(t) == chess.Piece(chess.PAWN, not learner)]
    if hit:
        return f"hitting {SIDE[not learner]}'s pawn on {chess.square_name(hit[0])}"
    target = facts.get("their_king_wing")
    if target in ("queenside", "kingside") and _wing(mv.to_square) == target and _advanced(mv.to_square, learner):
        return f"pushing the pawn toward {SIDE[not learner]}'s king"
    return None


# ---- the plan -----------------------------------------------------------------------

def _advanced(sq: int, side: chess.Color) -> bool:
    """The pawn stands on its side's fourth rank or further: a storm, not a support move."""
    r = chess.square_rank(sq)
    return (r if side == chess.WHITE else 7 - r) >= 3


def _wing(sq: int) -> str:
    f = chess.square_file(sq)
    return "queenside" if f <= 2 else ("kingside" if f >= 5 else "centre")


def _castled(b: chess.Board, side: chess.Color) -> Optional[str]:
    k = b.king(side)
    if k is None:
        return None
    f, r = chess.square_file(k), chess.square_rank(k)
    home = 0 if side == chess.WHITE else 7
    if r != home:
        return None
    return "short" if f >= 6 else ("long" if f <= 2 else None)


def plan_facts(board: chess.Board, moves: Sequence[chess.Move], start: int, learner: chess.Color
               ) -> Dict[str, Any]:
    """What the learning side's king and pawns did in the middlegame window, from the board."""
    b = board.copy()
    castle: Dict[chess.Color, Optional[str]] = {chess.WHITE: None, chess.BLACK: None}
    end = min(len(moves), start + PLAN_WINDOW)
    for mv in moves[:end]:                           # the first castling of each side, up to the window's end
        if b.is_castling(mv) and castle[b.turn] is None:
            castle[b.turn] = "long" if b.is_queenside_castling(mv) else "short"
        b.push(mv)
    b = board.copy()
    for mv in moves[:start]:
        b.push(mv)
    pawn_moves: List[Tuple[int, str, str]] = []      # (ply, square, kind)
    for i in range(start, end):
        mv = moves[i]
        p = b.piece_at(mv.from_square)
        if p and p.color == learner and p.piece_type == chess.PAWN:
            kind = "trade" if b.is_capture(mv) else "push"
            nb = b.copy(stack=False)
            nb.push(mv)
            if kind == "push" and any(nb.piece_at(t) == chess.Piece(chess.PAWN, not learner)
                                      for t in nb.attacks(mv.to_square)):
                kind = "break"
            if kind == "push" and not _advanced(mv.to_square, learner):
                kind = "support"
            pawn_moves.append((i, chess.square_name(mv.to_square), kind))
        b.push(mv)
    return {"own_castle": castle[learner], "their_castle": castle[not learner],
            "their_king_wing": _wing(b.king(not learner)) if b.king(not learner) is not None else None,
            "pawn_moves": pawn_moves}


def plan_sentence(f: Dict[str, Any], learner: chess.Color, after: str) -> str:
    """The middlegame plan in one or two plain sentences, from plan_facts only."""
    me, them = SIDE[learner], SIDE[not learner]
    parts = []
    if f["own_castle"]:
        parts.append(f"{me} castled {f['own_castle']}")
    wings: Dict[str, List[str]] = {}
    for _, sq, kind in f["pawn_moves"]:
        if kind != "support":
            wings.setdefault(_wing(chess.parse_square(sq)), []).append(sq)
    breaks = [sq for _, sq, kind in f["pawn_moves"] if kind == "break"]
    target = f["their_king_wing"] if f["their_king_wing"] in ("queenside", "kingside") else None
    storm = wings.get(target) if target else None
    if storm and len(storm) >= 2:
        sqs = ", ".join(storm[:3])
        where = f" toward {them}'s king, which had castled {f['their_castle']}" if f["their_castle"] else f" toward {them}'s king"
        parts.append(f"then pushed the {target} pawns to {sqs}{where}")
    elif breaks:
        parts.append(f"then broke with a pawn to {breaks[0]}, hitting {them}'s pawns")
    elif wings:
        wing, sqs = max(wings.items(), key=lambda kv: len(kv[1]))
        parts.append(f"then played on the {wing} with the pawns to {', '.join(sqs[:3])}")
    if not parts:
        return f"After {after}, {me} brought the pieces out and played in the middle of the board."
    if parts[0].startswith("then "):
        parts[0] = f"{me} " + parts[0][len("then "):]
    return f"The plan in this game: after {after}, " + ", and ".join(parts) + "."


def plan_stops(board: chess.Board, moves: Sequence[chess.Move], start: int, learner: chess.Color,
               facts: Dict[str, Any]) -> List[int]:
    """The plies of at most PLAN_STOPS learning-side moves where the plan shows on the board."""
    b = board.copy()
    for mv in moves[:start]:
        b.push(mv)
    end = min(len(moves), start + PLAN_WINDOW)
    target = facts["their_king_wing"]
    scored: List[Tuple[int, int]] = []
    for i in range(start, end):
        mv = moves[i]
        if b.turn != learner or i <= start:
            b.push(mv)
            continue
        p = b.piece_at(mv.from_square)
        score = 0
        if p and p.piece_type == chess.PAWN:
            kinds = {pm[2] for pm in facts["pawn_moves"] if pm[0] == i}
            if "break" in kinds:
                score = 3
            elif (target in ("queenside", "kingside") and _wing(mv.to_square) == target
                  and _advanced(mv.to_square, learner)):
                score = 3
            elif "trade" in kinds:
                score = 2
        if not score:
            # The reason the stop's own words will give (the same six moves the board plays).
            w = line_purposes(b, list(moves[i:i + LINE_PLIES]), learner)[0:1]
            if w and w[0] and w[0]["kind"] in ("attacks", "pins", "prepares", "open_file"):
                score = 2
        if score:
            scored.append((score, i))
        b.push(mv)
    picked: List[int] = []
    for score, i in sorted(scored, key=lambda t: (-t[0], t[1])):
        if all(abs(i - j) >= GAP for j in picked) and i - start >= GAP:
            picked.append(i)
        if len(picked) == PLAN_STOPS:
            break
    return sorted(picked)


# ---- the session --------------------------------------------------------------------

def _stop(board: chess.Board, moves: Sequence[chess.Move], ply: int, learner: chess.Color,
          master: str, closing: Optional[str], facts: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    b = board.copy()
    for mv in moves[:ply]:
        b.push(mv)
    line = list(moves[ply:ply + LINE_PLIES])
    sans, t = [], b.copy()
    for mv in line:
        sans.append(t.san(mv))
        t.push(mv)
    note = _pawn_note(b, line[0], facts, learner) if facts and line else None
    said = _move_sentences(b, line, learner, first_by=master, pawn_note=note)
    beats = [{"say": "What would you play here?", "board": "position", "upto": 0},
             {"say": said[0], "board": "played", "upto": 1}]
    if len(said) > 1:
        beats.append({"say": " ".join(said[1:]), "board": "played", "upto": len(sans)})
    out = {"ply": ply, "move_number": ply // 2 + 1, "fen": b.fen(), "mover": SIDE[b.turn].lower(),
           "is_user": True, "kinds": ["model"],
           "lines": {"played": {"san": sans[0], "moves": sans, "happened": True}},
           "beats": beats, "remember": closing or ""}
    return out


def find_model_game(fen: str, move: Optional[str], color: str, fetch: Fetch) -> Optional[Dict[str, Any]]:
    """The master game, and the ply of the teaching position in it, or None."""
    learner = chess.WHITE if color == "white" else chess.BLACK
    before = chess.Board(fen)
    if before.turn != learner:
        return None
    target = before.copy()
    mv = None
    if move:
        mv = target.parse_san(move)
        target.push(mv)
    data = fetch(MASTERS_URL, {"fen": target.fen(), "topGames": TOP_GAMES, "moves": 0, "recentGames": 0}) or {}
    games = [g for g in data.get("topGames") or [] if _score(g, color) > 0]   # never a game the learning side lost
    tried = []
    for g in sorted(games, key=lambda g: -_score(g, color)):
        pgn = fetch(MASTERS_PGN_URL.format(id=g["id"]), {})
        game = chess.pgn.read_game(io.StringIO(pgn or ""))
        if game is None or _speed(game.headers.get("Event", "")) == 2:
            continue
        tried.append((_speed(game.headers.get("Event", "")), -_score(g, color), len(tried), g, game))
        if tried[-1][0] == 0 and tried[-1][1] == -2:
            break                      # a classical game the learning side won: no better one
    for _, _, _, g, game in sorted(tried, key=lambda t: t[:3]):
        moves = list(game.mainline_moves())
        b = game.board()
        start = None
        for i, m in enumerate(moves):
            if _pos_key(b) == _pos_key(before) and (mv is None or m == mv):
                start = i
                break
            b.push(m)
        if start is None or len(moves) - start < MIN_PLIES_AFTER:
            continue
        h = game.headers
        return {"source": "lichess_masters", "source_id": g["id"], "white": h.get("White", ""),
                "black": h.get("Black", ""), "year": (h.get("Date") or "")[:4], "event": h.get("Event", ""),
                "result": h.get("Result", ""), "start_board": game.board(), "moves": moves, "start": start}
    return None


def build_model_session(fen: str, move: Optional[str], color: str, fetch: Fetch) -> Optional[Dict[str, Any]]:
    """The public Watch session for the objective, or None when no master game fits."""
    found = find_model_game(fen, move, color, fetch)
    if not found:
        return None
    learner = chess.WHITE if color == "white" else chess.BLACK
    moves, start, board0 = found["moves"], found["start"], found["start_board"]
    master = _surname(found["white"] if learner == chess.WHITE else found["black"])
    b = board0.copy()
    for m in moves[:start]:
        b.push(m)
    learn_san = b.san(moves[start])
    facts = plan_facts(board0, moves, start, learner)
    plan = plan_sentence(facts, learner, learn_san)
    plies = [start] + plan_stops(board0, moves, start, learner, facts)
    # The plan is the closing thought: said once, at the last stop, after the board has shown it.
    stops = [_stop(board0, moves, p, learner, master, plan if k == len(plies) - 1 else None,
                   facts if k else None) for k, p in enumerate(plies)]
    return {"game_id": model_id(fen, move, color), "user_color": color,
            "moves": [m.uci() for m in moves], "stops": stops, "opening": None,
            "opening_note": None, "trap_to_know": None,
            "model": {"source": found["source"], "source_id": found["source_id"],
                      "white": found["white"], "black": found["black"], "year": found["year"],
                      "event": found["event"], "result": found["result"], "plan": plan,
                      "learn_san": learn_san, "teaching_fen": fen}}
