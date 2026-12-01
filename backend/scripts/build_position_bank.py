"""The shared position bank every simulated actor plays from.

WHY A BANK, instead of each actor playing its own games. Condition 2 says
actor and control must be comparable in rating, position difficulty, time
control, phase and opportunity count -- everything except the behaviour
being tested. The cheapest way to guarantee that is not to match after
the fact but to make it true by construction: every actor faces THE SAME
positions, in the same order, against the same opponents. The only thing
that differs is which of the engine's ranked moves the actor reaches for
and how long it takes.

So the bank is built once: real positions from real games, each annotated
with Stockfish's ranked alternatives and their evaluations. An actor is
then a policy over the bank, and a whole sensitivity sweep costs no
engine time at all.

WHAT IS STORED, and at which layer (condition 7). Only L0 and L1:

  L0, from the game   fen, ply, colour, ratings, time control, result,
                      date, opening, legal move count, board facts
  L1, from Stockfish  the ranked legal moves with their evaluations

Nothing derived by our own code is stored, so nothing our own detectors
produce can leak into their own test. The observation fields the
detectors read are computed later by the real deriver from these.

THE LIMITATION, stated here because it is a real one. The trunk is
fixed: when an actor plays the engine's fourth choice the game does not
then follow his mistake, so his errors do not compound into the
positions he later faces. That is deliberate -- it is what makes the
actor and the control comparable -- and it means any detector about
compounding collapse needs the separate full-fidelity path, where the
game really does follow the move. Rows of that shape are marked in the
spec rather than quietly tested the wrong way.

Reads prod read-only. The URI comes from CHESSGURU_RO_URI in the
environment and is never written to the repository.

Run:  python scripts/build_position_bank.py --games 200 --out bank.json
"""

from __future__ import annotations

import argparse
import json
import os
import random
import sys
import time
from typing import Any, Dict, List, Optional

import chess
import chess.engine
import chess.pgn

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

SF_DEFAULT = (r"C:/Users/MIISCO/chess-tools/engine/stockfish"
              r"/stockfish-windows-x86-64-universal.exe")

#: One thread, fixed movetime. Lazy SMP above one thread makes a search
#: irreproducible, and a bank that cannot be rebuilt identically is not a
#: fixed measurement environment.
THREADS = 1
#: Width is free at a fixed movetime -- measured 2026-12-01, 128 ms/pos at
#: multipv 5 and 130 ms/pos at 16 -- and it is the width that decides how
#: bad a move an actor is able to play. At multipv 5 the median
#: best-minus-worst gap was 16cp, which cannot express a blunder at all.
MULTIPV = 16

#: An actor can only err where an error EXISTS. A quiet position where
#: every legal move is within 20cp affords no mistake, and counting it in
#: the denominator would understate every actor's rate and flatter every
#: detector. So each node records what loss is actually available, and a
#: scene's rate is read over eligible nodes only -- the same nodes for
#: actor and control, because the bank is shared.
ELIGIBLE_THRESHOLDS = (50, 100, 200, 300)


def _phase(board: chess.Board) -> str:
    men = len(board.piece_map())
    if board.fullmove_number <= 10:
        return "opening"
    if men <= 12:
        return "endgame"
    return "middlegame"


def _board_facts(board: chess.Board) -> Dict[str, Any]:
    """The structure dials, read off the board with no engine."""
    from services import board_facts as bf

    pawns_w = board.pieces(chess.PAWN, chess.WHITE)
    pawns_b = board.pieces(chess.PAWN, chess.BLACK)
    locked = 0
    for sq in pawns_w:
        ahead = sq + 8
        if 0 <= ahead < 64 and board.piece_at(ahead) == chess.Piece(
                chess.PAWN, chess.BLACK):
            locked += 1
    open_files = 0
    for f in range(8):
        fp = [chess.square(f, r) for r in range(8)]
        if not any(board.piece_type_at(s) == chess.PAWN for s in fp):
            open_files += 1
    wk, bk = board.king(chess.WHITE), board.king(chess.BLACK)
    castle_side = ""
    if wk is not None and bk is not None:
        wf, bfl = chess.square_file(wk), chess.square_file(bk)
        if (wf >= 5 and bfl <= 2) or (wf <= 2 and bfl >= 5):
            castle_side = "opposite"
        elif (wf >= 5 and bfl >= 5) or (wf <= 2 and bfl <= 2):
            castle_side = "same"
    return {
        "queens_on": bool(board.pieces(chess.QUEEN, chess.WHITE)
                          or board.pieces(chess.QUEEN, chess.BLACK)),
        "locked_pawns": locked,
        "open_files": open_files,
        "centre": ("closed" if locked >= 3 else
                   "open" if open_files >= 3 else "semi_open"),
        "castle_side": castle_side,
        "material_balance": sum(
            bf.VALUE.get(p.piece_type, 0) * (1 if p.color else -1)
            for p in board.piece_map().values()),
        "symmetrical": abs(len(pawns_w) - len(pawns_b)) <= 1,
        "zone_pressure_white": list(bf.zone_pressure(board, chess.WHITE)),
        "zone_pressure_black": list(bf.zone_pressure(board, chess.BLACK)),
    }


class EngineDied(Exception):
    """The engine process is gone. Distinct from a position it refused.

    On the first run of this script Stockfish died at trunk 140 and
    `_ranked` caught the exception and returned None, so every later call
    returned None, every later trunk came out empty and was skipped, and
    the only sign was a traceback from quit() at the very end. A silent
    engine death that keeps producing empty output is worse than a crash.
    """


def _ranked(engine: chess.engine.SimpleEngine, board: chess.Board,
            movetime_ms: int) -> Optional[List[Dict[str, Any]]]:
    """Stockfish's ranked moves with their evaluations, mover-relative.

    Raises EngineDied if the process is gone, so the caller can restart
    it. Returns None only when THIS position produced nothing usable.
    """
    try:
        info = engine.analyse(
            board, chess.engine.Limit(time=movetime_ms / 1000.0),
            multipv=MULTIPV, game=object())
    except (chess.engine.EngineTerminatedError,
            chess.engine.EngineError) as exc:
        raise EngineDied(str(exc))
    except Exception:
        return None
    if isinstance(info, dict):
        info = [info]
    out = []
    for item in info:
        pv = item.get("pv") or []
        if not pv:
            continue
        score = item.get("score")
        if score is None:
            continue
        rel = score.relative
        cp = rel.score(mate_score=100000)
        out.append({"uci": pv[0].uci(), "cp": int(cp) if cp is not None
                    else None,
                    "mate": rel.mate()})
    return out or None


def build(games: int, movetime: int, sf_path: str, seed: int,
          max_plies: int, checkpoint: str = "") -> Dict[str, Any]:
    from pymongo import MongoClient

    uri = os.environ.get("CHESSGURU_RO_URI")
    if not uri:
        raise SystemExit("CHESSGURU_RO_URI is not set. The credential "
                         "lives in the environment, never in the repo.")
    db = MongoClient(uri, serverSelectionTimeoutMS=30000
                     ).get_database("chess_coach")

    rng = random.Random(seed)
    cur = db["games"].aggregate([
        {"$match": {"pgn": {"$exists": True, "$ne": ""},
                    "user_color": {"$in": ["white", "black"]}}},
        {"$sample": {"size": games * 2}},
        {"$project": {"_id": 0, "game_id": 1, "pgn": 1, "user_color": 1,
                      "time_control": 1, "white_rating": 1,
                      "black_rating": 1, "opponent_rating": 1,
                      "rating_gap": 1, "result": 1, "opening": 1,
                      "platform": 1, "played_at_utc": 1}}],
        allowDiskUse=True)
    raw = list(cur)
    rng.shuffle(raw)

    def _start():
        e = chess.engine.SimpleEngine.popen_uci(sf_path)
        e.configure({"Threads": THREADS})
        return e

    engine = _start()
    restarts = 0
    refused = 0

    trunks: List[Dict[str, Any]] = []
    t0 = time.time()
    positions = 0
    for g in raw:
        if len(trunks) >= games:
            break
        try:
            import io as _io
            game = chess.pgn.read_game(_io.StringIO(g["pgn"]))
        except Exception:
            continue
        if game is None:
            continue
        board = game.board()
        user_white = g.get("user_color") == "white"
        nodes: List[Dict[str, Any]] = []
        ply = 0
        for mv in game.mainline_moves():
            if ply >= max_plies:
                break
            if board.turn == (chess.WHITE if user_white else chess.BLACK):
                if not board.is_game_over():
                    try:
                        ranked = _ranked(engine, board, movetime)
                    except EngineDied as exc:
                        restarts += 1
                        print("  ENGINE DIED (%s). restart #%d at trunk %d, "
                              "position %d" % (str(exc)[:60], restarts,
                                               len(trunks), positions),
                              flush=True)
                        try:
                            engine.close()
                        except Exception:
                            pass
                        engine = _start()
                        ranked = None
                    if ranked is None:
                        refused += 1
                    if ranked:
                        cps = [r["cp"] for r in ranked
                               if r["cp"] is not None]
                        avail = (max(cps) - min(cps)) if len(cps) >= 2 else 0
                        # Is this a real branching decision, or is every
                        # move the same? "Rushed the critical moment" is
                        # meaningless where nothing is at stake.
                        second = cps[1] if len(cps) >= 2 else None
                        critical = (second is not None
                                    and (cps[0] - second) >= 100)
                        nodes.append({
                            "ply": ply,
                            "fen": board.fen(),
                            "phase": _phase(board),
                            "legal": board.legal_moves.count(),
                            "played_uci": mv.uci(),
                            "ranked": ranked,
                            "available_loss": int(avail),
                            "eligible": {str(t): bool(avail >= t)
                                         for t in ELIGIBLE_THRESHOLDS},
                            "is_critical": bool(critical),
                            "facts": _board_facts(board),
                        })
                        positions += 1
            try:
                board.push(mv)
            except Exception:
                break
            ply += 1
        if len(nodes) < 8:
            continue
        trunks.append({
            "game_id": g.get("game_id"),
            "user_white": user_white,
            "time_control": g.get("time_control"),
            "white_rating": g.get("white_rating"),
            "black_rating": g.get("black_rating"),
            "opponent_rating": g.get("opponent_rating"),
            "rating_gap": g.get("rating_gap"),
            "result": g.get("result"),
            "opening": g.get("opening"),
            "platform": g.get("platform"),
            "played_at_utc": str(g.get("played_at_utc") or ""),
            "nodes": nodes,
        })
        if len(trunks) % 10 == 0:
            el = time.time() - t0
            print("  %d trunks, %d positions, %.0fs (%.2f pos/s), "
                  "%d restarts, %d positions refused"
                  % (len(trunks), positions, el,
                     positions / el if el else 0, restarts, refused),
                  flush=True)
        # Checkpoint, so an engine death late in a long run cannot cost
        # the whole run. It cost this one 140 trunks once already.
        if checkpoint and len(trunks) % 25 == 0 and trunks:
            with open(checkpoint, "w", encoding="utf-8") as fh:
                json.dump({"built": "partial", "engine":
                           os.path.basename(sf_path), "threads": THREADS,
                           "multipv": MULTIPV, "movetime_ms": movetime,
                           "seed": seed, "max_plies": max_plies,
                           "layers_stored": ["L0_moves", "L1_engine"],
                           "trunks": trunks}, fh)

    try:
        engine.quit()
    except Exception:
        pass
    return {
        "built": time.strftime("%Y-%m-%d %H:%M:%S"),
        "engine": os.path.basename(sf_path),
        "threads": THREADS, "multipv": MULTIPV, "movetime_ms": movetime,
        "seed": seed, "max_plies": max_plies,
        "layers_stored": ["L0_moves", "L1_engine"],
        "engine_restarts": restarts,
        "positions_refused": refused,
        "trunks": trunks,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--games", type=int, default=200)
    ap.add_argument("--movetime", type=int, default=120,
                    help="milliseconds per multi-PV search")
    ap.add_argument("--sf", default=SF_DEFAULT)
    ap.add_argument("--seed", type=int, default=20261201)
    ap.add_argument("--max-plies", type=int, default=120)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()

    bank = build(a.games, a.movetime, a.sf, a.seed, a.max_plies,
                 checkpoint=a.out + ".partial")
    with open(a.out, "w", encoding="utf-8") as fh:
        json.dump(bank, fh)
    n = sum(len(t["nodes"]) for t in bank["trunks"])
    print("wrote %s" % a.out)
    print("  %d trunks, %d decision nodes, multipv=%d, movetime=%dms"
          % (len(bank["trunks"]), n, MULTIPV, a.movetime))
    print("  %d engine restarts, %d positions the engine refused"
          % (bank["engine_restarts"], bank["positions_refused"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
