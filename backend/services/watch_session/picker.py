"""Which positions of a game become stops, and the lines each stop shows.

Ported from the Round 2 probe (screen2.py + stops2.py), with the rules Mohit
signed in docs/coach_session_engine_scope.md section 3.

  natural moves   up to three Maia-2 moves at the player's rating: the top move,
                  and the next two when Maia gives them at least NAT_P;
  stronger move   Maia-2's top move at the player's rating + STRONG;
  silence         the move played is the stronger move and costs under SILENT_LOSS;
  stop kinds      a natural move fails; the move played was not the stronger move
                  and it cost; a good move sets a trap the natural reply falls into.

Numbers are the probe's. Where they came from:
  MIN_PLY 12      Maia has no move history, so its opening picks are weak (Round 1).
  60 / 150 / 200  "good" <= 60 cp lost; "fails" >= 150 lost AND the mover is no
                  longer clearly better (> 150) after it; a trap reply loses >= 200.
                  Round 2 tightened the last two after a hand-read of 8 stops.
"""
from __future__ import annotations

import io
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import chess
import chess.engine
import chess.pgn

from services.watch_session.lines import (LINE_PLIES, best, branch, clip, end_cp, named, quiet,
                                          san_line, score_move, walk)

SCREEN_DEPTH = 14
LINE_DEPTH = 18
STRONG = 400
STRONG_CAP = 2100
MIN_PLY = 12
NAT_P = 0.10
FAIL_P = 0.15
GOOD = 60
FAIL = 150
CLEARLY_BETTER = 150
TRAP_REPLY_P = 0.25
SCREEN_REPLY_P = 0.20
TRAP_LOSS = 200
SILENT_LOSS = 100
LOST_ALREADY = -500
MAX_STOPS = 3
MIN_GAP = 4
CANDIDATES = 8

# (fen, player_elo, opponent_elo, k) -> [(uci, probability)], best first
NaturalMoves = Callable[[str, int, int, int], List[Tuple[str, float]]]


def maia_natural_moves(provider) -> NaturalMoves:
    """Adapt services.human_behavior_engine.Maia2Provider to (fen, elo, elo, k) -> top k."""
    from services.human_behavior_engine import MoveContext

    def natural(fen: str, elo_self: int, elo_opp: int, k: int) -> List[Tuple[str, float]]:
        dist = provider.predict(MoveContext(fen=fen, player_elo=int(elo_self), opponent_elo=int(elo_opp)),
                                top_k=max(k, 5))
        if dist is None:
            raise RuntimeError("Maia-2 returned nothing (model missing or failed)")
        return [(u, float(p)) for u, p in dist.top(k)]
    return natural


def screen_game(moves: Sequence[chess.Move], viewer_elo: int, user_is_white: bool,
                natural: NaturalMoves, eng: chess.engine.SimpleEngine) -> List[Dict[str, Any]]:
    """Pass 1: every position from MIN_PLY on, both sides."""
    low, high = int(viewer_elo), min(int(viewer_elo) + STRONG, STRONG_CAP)
    board = chess.Board()
    rows = []
    for ply, mv in enumerate(moves):
        if ply < MIN_PLY or board.is_game_over():
            board.push(mv)
            continue
        fen = board.fen()
        lo = natural(fen, low, low, 5)
        hi = natural(fen, high, high, 3)
        nat = [lo[0]] + [x for x in lo[1:3] if x[1] >= NAT_P]
        H = chess.Move.from_uci(hi[0][0])
        B, best_cp, _ = best(eng, board, SCREEN_DEPTH)
        cand = {chess.Move.from_uci(u) for u, _ in nat} | {H, mv}
        loss = {}
        for x in cand:
            sc = best_cp if x == B else score_move(eng, board, x, SCREEN_DEPTH)[0]
            loss[x.uci()] = best_cp - sc
        traps = []
        for G in {chess.Move.from_uci(u) for u, _ in nat} | {H}:
            if loss[G.uci()] > GOOD:
                continue
            b2 = board.copy()
            b2.push(G)
            if b2.is_game_over():
                continue
            rep = natural(b2.fen(), low, low, 3)
            RB, rb_cp, _ = best(eng, b2, SCREEN_DEPTH)
            for k, (ru, rp) in enumerate(rep[:2]):
                if k > 0 and rp < SCREEN_REPLY_P:
                    break
                R = chess.Move.from_uci(ru)
                r_cp = rb_cp if R == RB else score_move(eng, b2, R, SCREEN_DEPTH)[0]
                traps.append({"after": G.uci(), "reply": ru, "reply_p": round(rp, 3), "reply_loss": rb_cp - r_cp})
        rows.append({
            "ply": ply, "fen": fen, "mover": "white" if board.turn else "black",
            "is_user": board.turn == (chess.WHITE if user_is_white else chess.BLACK),
            "played": mv.uci(), "T": nat[0][0], "H": H.uci(), "nat": [[u, round(p, 3)] for u, p in nat],
            "B": B.uci() if B else None, "best_cp": best_cp, "loss": loss, "traps": traps,
            "levels": [low, high],
        })
        board.push(mv)
    return rows


def _candidates(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    out = []
    for r in rows:
        L = {k: clip(v) for k, v in r["loss"].items()}
        H, M = r["H"], r["played"]
        lh, lm = L.get(H, 0), L.get(M, 0)

        def still_fine(u: str) -> bool:
            return r["best_cp"] - L.get(u, 0) > CLEARLY_BETTER

        kinds = []
        fails = [u for u, p in r["nat"] if u != H and p >= FAIL_P and L.get(u, 0) >= FAIL and not still_fine(u)]
        if fails and lh <= GOOD:
            kinds.append(("tempting_fails", max(L[u] for u in fails) - lh))
        if M != H and lm >= FAIL and lh <= GOOD and not still_fine(M):
            kinds.append(("played_vs_stronger", lm - lh))
        traps = sorted([t for t in r["traps"] if L.get(t["after"], 999) <= GOOD
                        and t["reply_p"] >= TRAP_REPLY_P and clip(t["reply_loss"]) >= TRAP_LOSS],
                       key=lambda t: -clip(t["reply_loss"]))
        if traps:
            kinds.append(("trap_available", clip(traps[0]["reply_loss"])))
        if not kinds or r["best_cp"] <= LOST_ALREADY:
            continue
        if r["best_cp"] >= 700 and r["best_cp"] - lm >= 500:
            continue                  # nothing at stake: winning big, and the move played still wins
        out.append({**r, "fails": fails, "trap_cands": traps, "kinds": [k for k, _ in kinds],
                    "weight": max(w for _, w in kinds)})
    out.sort(key=lambda r: -r["weight"])
    picked: List[Dict[str, Any]] = []
    for r in out:
        if all(abs(r["ply"] - p["ply"]) >= MIN_GAP for p in picked):
            picked.append(r)
        if len(picked) == CANDIDATES:
            break
    return sorted(picked, key=lambda r: r["ply"])


def _trap(eng, board: chess.Board, r: Dict[str, Any], game: Sequence[chess.Move]) -> Optional[Dict[str, Any]]:
    for tr in r["trap_cands"]:
        G = chess.Move.from_uci(tr["after"])
        R = chess.Move.from_uci(tr["reply"])
        b2 = board.copy()
        b2.push(G)
        b3 = b2.copy()
        b3.push(R)
        _, _, pv = best(eng, b3, LINE_DEPTH)
        line = [G, R] + pv[:LINE_PLIES - 2]
        w = walk(board, line, board.turn)
        w["cp_at_end_for_mover"] = end_cp(eng, w, board.turn)
        repeats_game = r["played"] == tr["after"] and r["ply"] + 1 < len(game) and game[r["ply"] + 1] == R
        gain = walk(b3, line[2:], board.turn)["material_for_mover"]   # what the natural reply itself costs
        real = gain >= 3 or w["ends_in_mate"] or (bool(named(w, by="mover", after=2)) and gain >= 2)
        if real and not repeats_game:
            return {"label": "trap", "line_san": san_line(board, line)[:w["shown_plies"]], "reply_san": b2.san(R),
                    "after_san": board.san(G), "after_is_stronger": tr["after"] == r["H"],
                    "reply_p": tr["reply_p"], **w}
    return None


def pick_stops(rows: List[Dict[str, Any]], game: Sequence[chess.Move], eng: chess.engine.SimpleEngine
               ) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Pass 2: up to MAX_STOPS stops, each with its lines played deeper and named."""
    stops, dropped = [], []
    for r in _candidates(rows):
        if len(stops) == MAX_STOPS:
            break
        board = chess.Board(r["fen"])
        branches: List[Dict[str, Any]] = []
        seen = set()
        shown_natural = (r["fails"] or [r["T"]])[:2]
        plan = ([(r["played"], "played")]
                + [(u, "your_level" if i == 0 else "your_level_2") for i, u in enumerate(shown_natural)]
                + [(r["H"], "stronger")])
        for u, label in plan:
            if u in seen:
                for b in branches:
                    if b["uci"] == u:
                        b["also"] = b.get("also", []) + [label]
                continue
            seen.add(u)
            branches.append(branch(eng, board, chess.Move.from_uci(u), label, LINE_DEPTH,
                                   game_line=game[r["ply"]:] if label == "played" else None))
        trap = _trap(eng, board, r, game) if "trap_available" in r["kinds"] else None
        # The screen judged moves at SCREEN_DEPTH; the lines are played at LINE_DEPTH.
        # Re-judge at LINE_DEPTH so a label never says the opposite of its line
        # (2026-12-03 read: a "stronger players" move that lost a piece two moves later).
        _, deep_best, _ = best(eng, board, LINE_DEPTH)
        by_label = {}
        for b in branches:
            for lab in [b["label"]] + b.get("also", []):
                by_label[lab] = b
        deep_loss = {lab: clip(deep_best - b["cp_for_mover"]) for lab, b in by_label.items()}
        if deep_loss.get("stronger", 0) >= FAIL:
            dropped.append({"ply": r["ply"], "why": "stronger move fails at line depth"})
            continue
        kinds = [k for k in r["kinds"] if k != "trap_available" or trap]
        if "played_vs_stronger" in kinds and deep_loss.get("played", 0) < FAIL:
            kinds.remove("played_vs_stronger")
        if "tempting_fails" in kinds and not any(deep_loss.get(lab, 0) >= FAIL for lab in ("your_level", "your_level_2")
                                                 if lab in by_label and by_label[lab]["uci"] in r["fails"]):
            kinds.remove("tempting_fails")
        hypo = [b for b in branches if b["label"] != "played" and "played" not in b.get("also", [])]
        if trap:
            hypo.append(trap)
        if not kinds or not hypo or all(quiet(b) for b in branches + ([trap] if trap else [])):
            dropped.append({"ply": r["ply"], "why": "nothing the board can name" if kinds
                            else "no verdict survives at line depth"})
            continue
        stops.append({
            "ply": r["ply"], "move_number": r["ply"] // 2 + 1, "fen": r["fen"], "mover": r["mover"],
            "is_user": r["is_user"], "kinds": kinds, "weight": r["weight"], "levels": r["levels"],
            "best_san": board.san(chess.Move.from_uci(r["B"])) if r["B"] else None,
            "branches": branches, "trap": trap,
        })
    return stops, dropped


class UnsupportedGame(ValueError):
    """A game Watch cannot read: a variant, a set-up start, or moves that leave the rules of chess."""


def game_moves(pgn: str) -> List[chess.Move]:
    game = chess.pgn.read_game(io.StringIO(pgn or ""))
    if game is None:
        return []
    variant = (game.headers.get("Variant") or "standard").strip().lower()
    if variant not in ("standard", "chess", "from position") or game.headers.get("FEN")             or game.headers.get("SetUp") == "1":
        # 2026-12-03: a Racing Kings game, read as chess, left a position with no
        # white king and Stockfish exited on it.
        raise UnsupportedGame(f"not a standard game from the start (variant {variant!r})")
    moves = list(game.mainline_moves())
    board = chess.Board()
    for mv in moves:
        if mv not in board.legal_moves:
            raise UnsupportedGame("an illegal move in the game")
        board.push(mv)
        if not board.is_valid():
            raise UnsupportedGame("a position outside the rules of chess")
    return moves


def count_silent(rows: List[Dict[str, Any]]) -> int:
    return sum(1 for r in rows if r["played"] == r["H"] and clip(r["loss"].get(r["played"], 0)) < SILENT_LOSS)
