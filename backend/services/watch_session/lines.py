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
LINE_PLIES = 10        # longest line the walker looks at
PLAYED_PLAIN = 4       # the game's own line is shown this far when nothing is named
HYPO_PLAIN = 6         # a line that did not happen, likewise
END_DEPTH = 16         # depth for "who is better at the end of this line"

NAME = {chess.PAWN: "pawn", chess.KNIGHT: "knight", chess.BISHOP: "bishop", chess.ROOK: "rook",
        chess.QUEEN: "queen", chess.KING: "king"}
VALUE = {"pawn": 1, "knight": 3, "bishop": 3, "rook": 5, "queen": 9, "king": 0}
PROVERS = (("mate", mate_in_one_moves), ("fork", fork_moves), ("skewer", skewer_moves),
           ("free piece", free_material_moves))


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
         max_plain: int = HYPO_PLAIN, took_on: Optional[int] = None) -> Dict[str, Any]:
    """Replay a line; name each move the provers call a tactic; count what each side loses.

    took_on: the square the game's previous move captured on, if it captured. A first
    move that takes back there is a trade, never a "free piece" (2026-12-08, 227b774d:
    15...Nxe7 after 15.Bxe7 was told as "takes the bishop as a free piece")."""
    b = board.copy()
    events: List[Dict[str, Any]] = []
    captures: List[Dict[str, Any]] = []
    lost: Dict[str, List[str]] = {"mover": [], "other": []}
    prev = (took_on, True) if took_on is not None else None
    cut = None
    shown = 0
    extra = 0
    for i, mv in enumerate(moves):
        if mv not in b.legal_moves:
            break
        over = (cut is not None and i > cut) or (cut is None and i >= max_plain)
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
        if "mate" in tags:
            tags = ["mate"]
        if cut is None and any(t in ("mate", "fork", "skewer") for t in tags):
            cut = i + 3
        prev = (mv.to_square, b.is_capture(mv))
        who = "mover" if b.turn == mover else "other"
        cap = b.piece_at(mv.to_square) if b.is_capture(mv) else None
        if b.is_en_passant(mv):
            cap = chess.Piece(chess.PAWN, not b.turn)
        if cap:
            lost["other" if who == "mover" else "mover"].append(NAME[cap.piece_type])
            captures.append({"i": i, "san": san, "by": who, "took": NAME[cap.piece_type]})
        if tags:
            events.append({"i": i, "san": san, "by": who, "motifs": tags})
        b.push(mv)
        shown = i + 1
    worth = lambda names: sum(VALUE[n] for n in names)  # noqa: E731
    return {"events": events, "captures": captures, "mover_lost": lost["mover"], "other_lost": lost["other"],
            "material_for_mover": worth(lost["other"]) - worth(lost["mover"]),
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
    return False


def named(w: Dict[str, Any], by: Optional[str] = None, after: int = 0) -> List[Dict[str, Any]]:
    return [e for e in w["events"] if e["i"] >= after and (by is None or e["by"] == by)]


def quiet(w: Dict[str, Any]) -> bool:
    """Nothing the board can name, and no real change in material."""
    return not named(w) and abs(w["material_for_mover"]) < 2 and not w["ends_in_mate"]


def end_cp(eng: chess.engine.SimpleEngine, w: Dict[str, Any], mover: chess.Color) -> int:
    """Who is better at the end of the shown line, for the mover."""
    b = chess.Board(w["end_fen"])
    if b.is_checkmate():
        return CAP if b.turn != mover else -CAP
    if b.is_game_over():
        return 0
    _, cp, _ = best(eng, b, END_DEPTH)
    return clip(cp if b.turn == mover else -cp)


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
    w["takes_back_on"] = (chess.square_name(took_on) if took_on is not None and pv
                          and pv[0].to_square == took_on and board.is_capture(pv[0]) else None)
    w["cp_at_end_for_mover"] = end_cp(eng, w, board.turn)
    return {"label": label, "uci": move.uci(), "san": board.san(move), "cp_for_mover": clip(cp),
            "happened": game_line is not None, "line_san": san_line(board, pv)[:w["shown_plies"]], **w}
