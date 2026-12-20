"""Step 1 of 2 for "What will they play?": engine and Maia numbers, offline.

The opponent_reply items accepted ONE move (the Lichess line's reply) and
called every other move wrong. Lichess promises only that the SOLVER's move is
unique, never the reply, so this scores every legal reply once:

  depth 18 and 24   every legal move, in one search (MultiPV = all of them)
  depth 28          again, the best moves beside every move that sits near a
                    cut-off or changed side between 18 and 24
  Maia              how natural each move is at four levels. Kept for wording
                    only: it never decides whether a move is good.

Nothing here runs while a student waits, and nothing touches a database.
Step 2 (build_probe_judgements.py) turns the output into the table we ship.

    python scripts/score_probe_replies.py --engine <stockfish> --out raw.json
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Dict, List

import chess
import chess.engine

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

from services.probe_judgement import CUTS, points_behind, tier  # noqa: E402

PV_PLIES = 16          # enough to reach a quiet point and count the pieces
NEAR = (1.5, 2.0, 3.0)  # how close to each cut-off counts as "near" it


def _rows(infos, board: chess.Board) -> List[Dict[str, Any]]:
    out = []
    for i in infos:
        s = i["score"].pov(board.turn)
        out.append({"uci": i["pv"][0].uci(), "cp": s.score(), "mate": s.mate(), "depth": i["depth"],
                    "pv": [m.uci() for m in i["pv"][:PV_PLIES]]})
    return out


def _extend(eng, fen: str, pv: List[str]) -> List[str]:
    """A MultiPV line can stop after two moves; play it on so pieces can be counted."""
    b = chess.Board(fen)
    for u in pv:
        b.push_uci(u)
    pv = list(pv)
    while len(pv) < PV_PLIES and not b.is_game_over():
        more = eng.analyse(b, chess.engine.Limit(depth=18)).get("pv") or []
        if not more:
            break
        for m in more[:PV_PLIES - len(pv)]:
            b.push(m)
            pv.append(m.uci())
    return pv


def score_item(engine: str, item: Dict[str, Any], deep_s: float) -> Dict[str, Any]:
    board = chess.Board(item["fen"])
    n = board.legal_moves.count()
    out: Dict[str, Any] = {"item_id": item["item_id"], "fen": item["fen"], "stored": item["accept"][0]}
    with chess.engine.SimpleEngine.popen_uci(engine, timeout=60) as eng:
        eng.configure({"Threads": 1, "Hash": 512})
        out["engine"] = eng.id.get("name")
        for d in (18, 24):
            out[f"d{d}"] = _rows(eng.analyse(board, chess.engine.Limit(depth=d), multipv=n, game=d), board)
        a, b = points_behind(out["d18"]), points_behind(out["d24"])
        near = {u for u in b if tier(a[u]) != tier(b[u])
                or any(abs(b[u] - c) <= m for c, m in zip(CUTS, NEAR))}
        top = {u for u in b if b[u] <= CUTS[0] + 1 or a[u] <= 0.01} | {out["stored"]}
        out["d28"] = []
        if near and n > 1:
            roots = [chess.Move.from_uci(u) for u in sorted(near | top)]
            out["d28"] = _rows(eng.analyse(board, chess.engine.Limit(depth=28, time=deep_s),
                                           multipv=len(roots), root_moves=roots, game="deep"), board)
        for key in ("d24", "d28"):
            for r in out[key]:
                r["pv"] = _extend(eng, item["fen"], r["pv"])
    print(item["item_id"], n, "legal;", len(out["d28"]), "searched again", flush=True)
    return out


def add_maia(rows: List[Dict[str, Any]], weights_dir: str) -> None:
    from maia2 import inference, model
    m = model.from_pretrained(type="rapid", device="cpu", save_root=weights_dir)
    prepared = inference.prepare()
    for r in rows:
        r["maia"] = {}
        for elo in (900, 1100, 1300, 1500):
            probs, _ = inference.inference_each(m, prepared, r["fen"], elo, elo)
            r["maia"][str(elo)] = probs


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--engine", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--items", default=os.path.join(HERE, "data", "probe_items.json"),
                    help="the items to score; new ones are scored here before they join the bank")
    ap.add_argument("--maia-weights", help="folder holding rapid_model.pt; omit to skip Maia")
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--deep-seconds", type=float, default=240)
    ap.add_argument("--redo-below", type=int, metavar="DEPTH",
                    help="score again only the items of --out whose deep search stopped short of DEPTH")
    args = ap.parse_args()
    with open(args.items, encoding="utf-8") as fh:
        items = [i for i in json.load(fh)["items"]
                 if i["task"] == "opponent_reply" and not i["answer_is_none"]]
    old: Dict[str, Any] = {}
    if args.redo_below:
        with open(args.out, encoding="utf-8") as fh:
            old = {r["item_id"]: r for r in json.load(fh)}
        items = [i for i in items if old[i["item_id"]]["d28"]
                 and min(r["depth"] for r in old[i["item_id"]]["d28"]) < args.redo_below]
    t = time.time()
    with ThreadPoolExecutor(args.workers) as ex:
        rows = list(ex.map(lambda i: score_item(args.engine, i, args.deep_seconds), items))
    if args.maia_weights:
        add_maia(rows, args.maia_weights)
    if old:
        for r in rows:
            r.setdefault("maia", old[r["item_id"]].get("maia"))
            old[r["item_id"]] = r
        rows = list(old.values())
    with open(args.out, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(rows, fh, indent=1)
    print(len(rows), "items,", sum(len(r["d24"]) for r in rows), "moves,", round(time.time() - t), "s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
