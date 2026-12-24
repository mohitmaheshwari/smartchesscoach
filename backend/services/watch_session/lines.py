"""Lines on the board for "Watch with coach": engine helpers and the line walker.

Ported from the Round 1 and Round 2 probes (docs/coach_session_engine_scope.md).
Every truth rule the probes learned lives here:
  - a line is never cut in the middle of a trade: the recapture is shown;
  - a recapture is a trade, never a "free piece";
  - a mate overrides the fork and skewer tags that also fire on it;
  - a line stops three plies after its first fork, skewer or mate;
  - in a line that did not happen, a piece the mover gives up while the line
    still ends well for them is a sacrifice whose point lies past what we can
    show, so the line is cut before it.
Pattern names come only from the board provers in services.tactic_opportunity.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence, Tuple

import chess
import chess.engine

from services.tactic_opportunity import (fork_moves, free_material_moves, mate_in_one_moves,
                                         skewer_moves)

MATE = 10000
CAP = 1000             # scores are clipped here so a mate never swamps a sum
LINE_PLIES = 14        # longest line the walker looks at (10 until 18 Dec: losses landed past it)
PLAYED_PLAIN = 4       # the game's own line is shown this far when nothing is named
HYPO_PLAIN = 6         # a line that did not happen, likewise
END_DEPTH = 16         # depth for "who is better at the end of this line"
TRADE_PLIES = 8        # how far past its end a line may be played to finish a trade

NAME = {chess.PAWN: "pawn", chess.KNIGHT: "knight", chess.BISHOP: "bishop", chess.ROOK: "rook",
        chess.QUEEN: "queen", chess.KING: "king"}
VALUE = {"pawn": 1, "knight": 3, "bishop": 3, "rook": 5, "queen": 9, "king": 0}
PROVERS = (("mate", mate_in_one_moves), ("fork", fork_moves), ("skewer", skewer_moves),
           ("free piece", free_material_moves))


def _trapped_by(after: chess.Board, side: chess.Color) -> List[Dict[str, str]]:
    """The other side's pieces that `side`'s move just left trapped: [{"piece", "square"}]."""
    from services.board_concepts import enemy_trapped_pieces
    try:
        return [{"piece": t["piece"], "square": t["square"]} for t in enemy_trapped_pieces(after, side)]
    except Exception:         # noqa: BLE001 - a position the rule cannot read names nothing
        return []


def _lost_later(after: chess.Board, rest: Sequence[chess.Move], sq: int) -> bool:
    """The piece on `sq` is taken later in the engine's line (followed as it moves).

    2026-12-09, e61fceff move 8: the board rule called a queen trapped after Rf1, and
    the line's next move was Qxg2, out and safe. A trapped piece is named only when
    the line goes on to win it."""
    b = after.copy(stack=False)
    owner = b.color_at(sq)
    for mv in rest:
        if mv not in b.legal_moves:
            return False
        if mv.to_square == sq and b.turn != owner:
            return True
        if mv.from_square == sq:
            sq = mv.to_square
        b.push(mv)
    return False


def clip(x: int) -> int:
    return max(-CAP, min(CAP, int(x)))


def cp_of(score: chess.engine.PovScore, pov: chess.Color) -> int:
    s = score.pov(pov)
    if s.is_mate():
        m = s.mate()
        return MATE - abs(m) * 10 if m > 0 else -MATE + abs(m) * 10
    return int(s.score())


def best(eng: chess.engine.SimpleEngine, board: chess.Board, depth: int
         ) -> Tuple[Optional[chess.Move], int, List[chess.Move]]:
    """The engine's move, its score for the side to move, and its line."""
    info = eng.analyse(board, chess.engine.Limit(depth=depth))
    pv = info.get("pv") or []
    return (pv[0] if pv else None), cp_of(info["score"], board.turn), pv


def score_move(eng: chess.engine.SimpleEngine, board: chess.Board, move: chess.Move, depth: int
               ) -> Tuple[int, List[chess.Move]]:
    """The mover's score after `move`, and the engine line that starts with it."""
    info = eng.analyse(board, chess.engine.Limit(depth=depth), root_moves=[move])
    return cp_of(info["score"], board.turn), info.get("pv") or [move]


def san_line(board: chess.Board, moves: Sequence[chess.Move]) -> List[str]:
    b = board.copy()
    out = []
    for mv in moves:
        if mv not in b.legal_moves:
            break
        out.append(b.san(mv))
        b.push(mv)
    return out


def walk(board: chess.Board, moves: Sequence[chess.Move], mover: chess.Color,
         max_plain: int = HYPO_PLAIN, took_on: Optional[int] = None, whole: bool = False) -> Dict[str, Any]:
    """Replay a line; name each move the provers call a tactic; count what each side loses.

    whole: every move given is replayed. Without it the line stops soon after a tactic,
    which is right for a line still being cut and wrong for one that is already cut.

    took_on: the square the game's previous move captured on, if it captured. A first
    move that takes back there is a trade, never a "free piece" (2026-12-08, 227b774d:
    15...Nxe7 after 15.Bxe7 was told as "takes the bishop as a free piece")."""
    b = board.copy()
    events: List[Dict[str, Any]] = []
    captures: List[Dict[str, Any]] = []
    lost: Dict[str, List[str]] = {"mover": [], "other": []}
    promoted: Dict[str, List[str]] = {"mover": [], "other": []}
    prev = (took_on, True) if took_on is not None else None
    cut = None
    shown = 0
    extra = 0
    seen_trapped: set = set()
    for i, mv in enumerate(moves):
        if mv not in b.legal_moves:
            break
        over = not whole and ((cut is not None and i > cut) or (cut is None and i >= max_plain))
        recapture = prev is not None and prev[1] and b.is_capture(mv) and mv.to_square == prev[0]
        if over:
            if recapture and extra < 2:
                extra += 1            # never stop in the middle of a trade
            else:
                break
        san = b.san(mv)
        tags = []
        for name, fn in PROVERS:
            if name == "free piece" and recapture:
                continue              # taking back is a trade, not a free piece
            try:
                if mv in fn(b):
                    tags.append(name)
            except Exception:         # noqa: BLE001 - a prover that cannot read a position names nothing
                pass
        prev = (mv.to_square, b.is_capture(mv))
        who = "mover" if b.turn == mover else "other"
        cap = b.piece_at(mv.to_square) if b.is_capture(mv) else None
        if b.is_en_passant(mv):
            cap = chess.Piece(chess.PAWN, not b.turn)
        if cap:
            lost["other" if who == "mover" else "mover"].append(NAME[cap.piece_type])
            captures.append({"i": i, "san": san, "by": who, "took": NAME[cap.piece_type]})
        if mv.promotion:
            # A pawn that queens is material too (18 Dec, B: "after Rd4+ the e-pawn queens").
            promoted[who].append(NAME[mv.promotion])
            tags.append("promotion")
        side = b.turn
        b.push(mv)
        shown = i + 1
        # A move that leaves a piece of the other side attacked with no safe square
        # (2026-12-09, Mohit: "you take a piece but it traps your bigger piece").
        # board_concepts.enemy_trapped_pieces is the checked trapped-piece rule
        # (measured on Lichess trappedPiece puzzles); a mate outranks it.
        trapped = [] if "mate" in tags else _trapped_by(b, side)
        trapped = [t for t in trapped if (side, t["piece"]) not in seen_trapped    # each piece named once
                   and _lost_later(b, moves[i + 1:], chess.parse_square(t["square"]))]
        seen_trapped.update((side, t["piece"]) for t in trapped)
        if trapped:
            tags.append("trapped piece")
        if "mate" in tags:
            tags = ["mate"]
        if cut is None and any(t in ("mate", "fork", "skewer", "trapped piece") for t in tags):
            cut = i + 3
        if tags:
            ev = {"i": i, "san": san, "by": who, "motifs": tags}
            if trapped:
                ev["trapped"] = trapped
            events.append(ev)
    worth = lambda names: sum(VALUE[n] for n in names)  # noqa: E731
    gain = lambda names: sum(VALUE[n] - 1 for n in names)  # noqa: E731
    return {"events": events, "captures": captures, "mover_lost": lost["mover"], "other_lost": lost["other"],
            "mover_promoted": promoted["mover"], "other_promoted": promoted["other"],
            "material_for_mover": worth(lost["other"]) - worth(lost["mover"])
                                  + gain(promoted["mover"]) - gain(promoted["other"]),
            "ends_in_mate": b.is_checkmate(), "end_fen": b.fen(), "shown_plies": shown}


EARLY_PLIES = 6        # the first move and the opponent's first three replies (plies 0-5)
EARLY_LOSS = 2         # pawns


def loss_shows_early(w: Dict[str, Any], mover: chess.Color, plies: int = EARLY_PLIES) -> bool:
    """The line shows the first move failing within the opponent's first three replies.

    Either the mover is mated within those plies, or the mover is down at least
    EARLY_LOSS pawns (counting the first move's own capture) and still down after
    the next move, so a trade in progress (Qxb7 ... Qxb7 Bxb7) never counts as a loss.
    Measured on the 50 Round 2 games (scope section 9.0): 16 of 31 avoided
    looks-free captures pass.
    """
    shown = w["shown_plies"]
    end = chess.Board(w["end_fen"])
    if w["ends_in_mate"] and end.turn == mover and shown <= plies:
        return True
    net = [0] * shown
    for c in w.get("captures") or []:
        v = VALUE[c["took"]] * (1 if c["by"] == "mover" else -1)
        for i in range(c["i"], shown):
            net[i] += v
    for i in range(min(plies, shown)):
        if net[i] <= -EARLY_LOSS and (i + 1 >= shown or net[i + 1] <= -EARLY_LOSS):
            return True
    # Or the other side traps one of the mover's pieces within those plies, and that
    # piece is worth more than what the mover had won by then (2026-12-09: the
    # trapped piece is lost later, past the plies the line shows).
    for e in w.get("events") or []:
        if e["by"] == "other" and e["i"] < plies:
            for t in e.get("trapped") or []:
                if VALUE.get(t["piece"], 0) - max(0, net[e["i"]]) >= EARLY_LOSS:
                    return True
    return False


def gain_shows_at(w: Dict[str, Any], mover: chess.Color, min_gain: int = 1) -> Optional[int]:
    """The first ply (0 = the first move) at which the line shows the mover ahead and staying
    ahead, or None. The mirror of loss_shows_early, for a chance taken.

    Ahead: the mover delivers mate, or has won at least `min_gain` pawns (counting the first
    move's own capture) and is still up that much after the next move, so a trade in progress
    never counts as a gain."""
    shown = w["shown_plies"]
    if w["ends_in_mate"] and chess.Board(w["end_fen"]).turn != mover:
        return shown - 1
    net = [0] * shown
    for c in w.get("captures") or []:
        v = VALUE[c["took"]] * (1 if c["by"] == "mover" else -1)
        for i in range(c["i"], shown):
            net[i] += v
    for i in range(shown):
        if net[i] >= min_gain and (i + 1 >= shown or net[i + 1] >= min_gain):
            return i
    return None


def named(w: Dict[str, Any], by: Optional[str] = None, after: int = 0) -> List[Dict[str, Any]]:
    return [e for e in w["events"] if e["i"] >= after and (by is None or e["by"] == by)]


def quiet(w: Dict[str, Any]) -> bool:
    """Nothing the board can name, and no real change in material."""
    return not named(w) and abs(w["material_for_mover"]) < 2 and not w["ends_in_mate"]


def cost_reasons(bad: Dict[str, Any], better: Optional[Dict[str, Any]], mover: str = "you",
                 other: str = "your opponent") -> List[Dict[str, Any]]:
    """Why `bad`'s first move costs its side something, proved on the board (scope section 19).

    Both are branches from the same position; `better` is the line of the better move, or
    None. Each reason is {"why", "moves", "words"}: the fact, and the moves and words that
    name it. Who stands better at the end is never a reason. An empty list means nothing is
    proved, so the move is never called a mistake."""
    out: List[Dict[str, Any]] = []
    first = {w["san"].rstrip("+#") for w in (bad, better) if w}

    def add(why: str, moves: Sequence[str], words: Sequence[str]) -> None:
        # Naming the move that was played, or the better one, is not a reason.
        out.append({"why": why, "words": sorted(set(words)),
                    "moves": sorted({m.rstrip("+#") for m in moves} - first)})

    def taken(w: Dict[str, Any], by: str) -> List[Dict[str, Any]]:
        return [c for c in w.get("captures") or [] if c["by"] == by]

    def listed(names: Sequence[str]) -> str:
        return ", ".join(names) or "nothing"

    net = bad["material_for_mover"]
    if bad["ends_in_mate"] and len(bad["line_san"]) % 2 == 0:      # the other side plays the last move
        add(f"it allows mate: {bad['line_san'][-1]} by {other}", bad["line_san"][-1:], ["mate", "checkmate"])
    if net < 0:
        caps = [c["san"] for c in taken(bad, "other")]
        add(f"in its line {mover} lose more than {mover} get: {mover} lose {listed(bad['mover_lost'])}"
            f"{' to ' + ', '.join(caps) if caps else ''}, and get {listed(bad['other_lost'])}", caps, bad["mover_lost"])
    for e in named(bad, by="other"):
        if "promotion" in e["motifs"]:
            add(f"it lets {other} make a queen with {e['san']}", [e["san"]], ["queen", "promote", "promotes"])
    for e in named(bad, by="other"):
        # A trapped piece the line has not taken yet is counted as lost.
        traps = [t["piece"] for t in e.get("trapped") or []
                 if net - (VALUE[t["piece"]] if t["piece"] not in bad["mover_lost"] else 0) <= 0]
        got = [c["took"] for c in taken(bad, "other") if c["i"] == e["i"]]
        for m in e["motifs"]:
            if m in ("fork", "skewer") and net <= 0:
                add(f"it lets {other} play {e['san']}, a {m}", [e["san"]], [m] + got)
            elif m == "trapped piece" and traps:
                add(f"it lets {other} play {e['san']}, which traps the {' and the '.join(traps)}",
                    [e["san"]], ["trap", "trapped"] + traps)
    if better:
        if better["material_for_mover"] > max(0, net):
            add(f"{better['san']} instead leaves {mover} with more: {mover} take {listed(better['other_lost'])} "
                f"and lose {listed(better['mover_lost'])}", [c["san"] for c in taken(better, "mover")],
                better["other_lost"])
        # A tactic both lines have is nothing the move played gave up.
        had = {m for e in named(bad, by="mover") for m in e["motifs"]}
        for e in named(better, by="mover"):
            got = [c["took"] for c in taken(better, "mover") if c["i"] == e["i"]]
            for m in e["motifs"]:
                if m not in had and (m == "mate" or (m in ("fork", "skewer", "free piece")
                                                     and better["material_for_mover"] >= net)):
                    say = f"takes a free {got[0]}" if m == "free piece" and got else f"is a {m}"
                    add(f"{better['san']} instead leads to {e['san']} by {mover}, which {say}" if e["i"]
                        else f"{better['san']} instead {say}", [e["san"]],
                        got + ["mate", "checkmate"] if m == "mate" else got + m.split()[:1])
    return out


def end_cp(eng: chess.engine.SimpleEngine, w: Dict[str, Any], mover: chess.Color) -> int:
    """Who is better at the end of the shown line, for the mover."""
    b = chess.Board(w["end_fen"])
    if b.is_checkmate():
        return CAP if b.turn != mover else -CAP
    if b.is_game_over():
        return 0
    _, cp, _ = best(eng, b, END_DEPTH)
    return clip(cp if b.turn == mover else -cp)


def _balance(board: chess.Board, moves: Sequence[chess.Move]) -> List[int]:
    """The first mover's material after each ply (captures and promotions), from the start."""
    b, mover, out, bal = board.copy(), board.turn, [], 0
    for mv in moves:
        if mv not in b.legal_moves:
            break
        sign = 1 if b.turn == mover else -1
        cap = chess.PAWN if b.is_en_passant(mv) else b.piece_type_at(mv.to_square) if b.is_capture(mv) else None
        if cap:
            bal += sign * VALUE[NAME[cap]]
        if mv.promotion:
            bal += sign * (VALUE[NAME[mv.promotion]] - 1)
        b.push(mv)
        out.append(bal)
    return out


def settles_at(board: chess.Board, moves: Sequence[chess.Move], shown: int) -> Optional[int]:
    """How far to show a line so the material count is the one at its end, or None if the shown
    part already ends there. The last ply where the count changes, plus nothing more."""
    bal = _balance(board, moves)
    if not bal or shown >= len(bal):
        return None
    at = bal[shown - 1] if shown else 0
    if bal[-1] == at:
        return None
    last = max(i for i in range(len(bal)) if bal[i] != (bal[i - 1] if i else 0))
    return last + 1 if last + 1 > shown else None


def trade_left(board: chess.Board, after: Sequence[chess.Move]) -> int:
    """How many of the moves that follow a line belong to a trade the line stopped inside.

    20 Dec 2026, h23: the line ended on ...Nxc3 and the words said "you get nothing"; the next
    move was bxc3, taking the knight. A trade is running when the very next move changes the
    material. It is over when two moves in a row change nothing (or the game is)."""
    bal = _balance(board, after[:TRADE_PLIES])
    last = 0
    for i, now in enumerate(bal):
        if now != (bal[i - 1] if i else 0):
            last = i + 1
        elif i + 1 - last >= (2 if last else 1):
            break
    end = board.copy()
    for mv in after[:last]:
        end.push(mv)
    if last and last < len(after) and end.gives_check(after[last]):
        end.push(after[last])
        if end.is_checkmate():
            return last + 1            # the trade ends in mate: show it
    return last


def branch(eng: chess.engine.SimpleEngine, board: chess.Board, move: chess.Move, label: str,
           depth: int, game_line: Optional[Sequence[chess.Move]] = None,
           took_on: Optional[int] = None) -> Dict[str, Any]:
    """One line from the stop position. The game's own line comes from the game, never the engine.

    took_on: where the game's previous move captured, so a first move taking back there is a trade."""
    cp, pv = score_move(eng, board, move, depth)
    if game_line is not None:
        pv = list(game_line[:LINE_PLIES])
        w = walk(board, pv, board.turn, max_plain=PLAYED_PLAIN, took_on=took_on)
    else:
        pv = pv[:LINE_PLIES]
        w = walk(board, pv, board.turn, took_on=took_on)
        sac = [e for e in w["events"] if e["by"] == "other" and "free piece" in e["motifs"]]
        if sac and sac[0]["i"] >= 2 and end_cp(eng, w, board.turn) > 150:
            pv = pv[:sac[0]["i"] - 1]
            w = walk(board, pv, board.turn, took_on=took_on)
    settle = settles_at(board, pv, w["shown_plies"])
    if settle is not None:
        # The reason must be on the board the student sees: the line is shown as far as the
        # material settles (18 Dec, A: "the loss comes after the shown line ends", 7 of 32).
        w = walk(board, pv[:settle], board.turn, took_on=took_on, whole=True)
    # ... and it never stops inside a trade, whatever cut it (20 Dec 2026: 14 plies, a short
    # engine line). The game's own line is finished with the game's moves, never the engine's.
    end = chess.Board(w["end_fen"])
    if not end.is_game_over():
        n = w["shown_plies"]
        after = list(game_line[n:]) if game_line is not None else best(eng, end, END_DEPTH)[2]
        more = trade_left(end, after)
        if more:
            pv = list(pv[:n]) + list(after[:more])
            w = walk(board, pv, board.turn, took_on=took_on, whole=True)
    w["takes_back_on"] = (chess.square_name(took_on) if took_on is not None and pv
                          and pv[0].to_square == took_on and board.is_capture(pv[0]) else None)
    w["cp_at_end_for_mover"] = end_cp(eng, w, board.turn)
    return {"label": label, "uci": move.uci(), "san": board.san(move), "cp_for_mover": clip(cp),
            "happened": game_line is not None, "line_san": san_line(board, pv)[:w["shown_plies"]],
            "trade_done": True, **w}       # read by same_piece.nothing_back_problems
