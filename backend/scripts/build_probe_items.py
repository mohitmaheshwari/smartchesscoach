"""Build the probe item bank from an outside label set.

WHY NOT AUTHOR THEM BY HAND
---------------------------
Three hand-authored test positions were thrown away on 2026-12-01 for
being wrong chess that read fine in prose -- a king placement that handed
White a standing mate, "a defended piece is a harmless attack" (it is
not: a queen defended by a rook and attacked by a bishop still loses 900
for 330), and "a check can never be neglected" (a reply that walks into
mate does not answer it). An item bank I write from reasoning would carry
the same error rate into the one surface a real person sees.

So every item here comes from `lichess_puzzles` in prod -- 4,423,645 rows
whose solutions were verified by somebody else's engine, which makes them
an independent label set rather than our own opinion replayed back at us.
Each item records exactly which field its truth came from.

WHAT EACH PUZZLE GIVES, AND HOW IT MAPS
---------------------------------------
Verified 2026-12-02 against a live document:

    fen       the position BEFORE the setup move
    moves[0]  the opponent's setup move
    moves[1]  the solver's move          <- verified truth
    moves[2]  the opponent's best reply  <- also verified truth

So pushing moves[0] gives the position to present, moves[1] is the
accepted answer, and moves[2] answers "what will he do back" -- which is
CG-15-06's whole question and the reason that row is buildable at all.

THE ITEMS THIS BUILDS
---------------------
  CG-05-02  board_move. A defensiveMove position, UNCUED: the prompt does
            not say a threat exists, because saying so measures whether
            he can defend when told, not whether he notices.
  CG-15-06  opponent_reply. He plays the solution, then names the reply.
            accept = moves[2].
  CG-08-01  concept_discrimination, WITH CONTROLS. "Can you win material
            with a knight fork here?" Real items are fork puzzles whose
            solution moves a knight; controls are mate puzzles carrying
            no fork theme, where the answer is no. Absence of a label is
            not proof of absence, which is why it is stated on the item
            -- the same control shape measured 0.0% false positives for
            CG-08-24 and 2.75% for CG-05-02.

NOT BUILT HERE: CG-15-08. Candidate generation needs required candidate
CLASSES grouped by mechanism, and no lichess field carries that. Deriving
classes from one solution move would invent the denominator, which is the
exact shape of the 87% fork-miss artifact. It needs authoring, and it is
better absent than fabricated.

USAGE
    set CHESSGURU_RO_URI in the environment, then
    python scripts/build_probe_items.py [--per-kind 40]

The connection string is read from the environment and never written to
the output or to this file.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import sys
from typing import Any, Dict, List, Optional

import chess

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(HERE, "data", "probe_items.json")

# Prompts are deliberately flat. "Your move." does not hint that anything
# is wrong; a prompt that says "you are under attack!" turns an awareness
# probe into a defence probe.
PROMPTS = {
    "cg_05_02": "Your move.",
    "cg_15_06": "You played {played}. What is the opponent's strongest reply?",
    "cg_08_01": "Can you win material with a knight fork here?",
}


def _replay(fen: str, ucis: List[str], n: int) -> Optional[chess.Board]:
    """Push the first n moves, or None if the stored line disagrees with
    itself. A puzzle whose own moves are not legal from its own FEN is
    dropped rather than repaired: a silently repaired item is an item
    whose truth nobody checked."""
    try:
        board = chess.Board(fen)
    except Exception:
        return None
    for uci in ucis[:n]:
        try:
            mv = chess.Move.from_uci(uci)
        except Exception:
            return None
        if mv not in board.legal_moves:
            return None
        board.push(mv)
    return board


def _san(fen: str, uci: str) -> Optional[str]:
    try:
        board = chess.Board(fen)
        return board.san(chess.Move.from_uci(uci))
    except Exception:
        return None


def _item(**kw: Any) -> Dict[str, Any]:
    base = {
        "control_kind": "real",
        "accept": [],
        "required_classes": [],
        "class_of_move": {},
        "answer_is_none": False,
        "max_taps": 2,
        "imposed_time_s": None,
        "note": "",
    }
    base.update(kw)
    return base


def build(coll, per_kind: int, seed: int = 7) -> List[Dict[str, Any]]:
    rng = random.Random(seed)
    items: List[Dict[str, Any]] = []

    # ---- CG-05-02 and CG-15-06, from defensiveMove --------------------
    # Over-fetch: a good share of rows are dropped for having too short a
    # line or a line that will not replay.
    pool = list(coll.find({"themes": "defensiveMove"},
                          {"_id": 0, "puzzle_id": 1, "fen": 1, "moves": 1,
                           "rating": 1, "themes": 1}).limit(per_kind * 12))
    rng.shuffle(pool)
    n502 = n1506 = 0
    for p in pool:
        moves = list(p.get("moves") or [])
        if len(moves) < 2:
            continue
        after_setup = _replay(p["fen"], moves, 1)
        if after_setup is None:
            continue
        presented = after_setup.fen()

        if n502 < per_kind:
            san = _san(presented, moves[1])
            if san:
                items.append(_item(
                    item_id="p502-%s" % p["puzzle_id"],
                    row_ids=["CG-05-02", "CG-24-02"],
                    task="board_move", fen=presented,
                    accept=[moves[1], san],
                    truth_source="lichess_puzzles/%s moves[1], solver's "
                                 "verified move" % p["puzzle_id"],
                    prompt=PROMPTS["cg_05_02"],
                    rating=p.get("rating"),
                    note="uncued: the prompt does not say a threat exists",
                ))
                n502 += 1

        # CG-15-06 needs a THIRD move: the opponent's verified reply.
        if n1506 < per_kind and len(moves) >= 3:
            after_solution = _replay(p["fen"], moves, 2)
            if after_solution is None:
                continue
            reply_fen = after_solution.fen()
            reply_san = _san(reply_fen, moves[2])
            played_san = _san(presented, moves[1])
            if reply_san and played_san:
                items.append(_item(
                    item_id="p1506-%s" % p["puzzle_id"],
                    row_ids=["CG-15-06", "CG-24-02"],
                    task="opponent_reply", fen=reply_fen,
                    accept=[moves[2], reply_san],
                    truth_source="lichess_puzzles/%s moves[2], the "
                                 "opponent's verified reply" % p["puzzle_id"],
                    prompt=PROMPTS["cg_15_06"].format(played=played_san),
                    rating=p.get("rating"),
                    note="position is after his own verified move, so the "
                         "side to move is the opponent",
                ))
                n1506 += 1
        if n502 >= per_kind and n1506 >= per_kind:
            break

    # ---- CG-15-06 CONTROLS: there is no reply to predict --------------
    #
    # Found by scripts/probe_actor.py on 2026-12-02: every CG-15-06 item
    # was control_kind="real", so the row could never satisfy its own
    # control gate and abstained for EVERY actor, including the one who
    # answered all 60 items correctly. 41 unit tests missed it because
    # each supplied its own synthetic control. The row was right and the
    # bank was incomplete.
    #
    # The control is a position where the solver's move is MATE: asked
    # for the opponent's strongest reply, the true answer is that there
    # is none. Verifiable on the board with is_checkmate(), so this is
    # the one control shape here that needs no label at all.
    mates = list(coll.find({"themes": {"$in": ["mateIn1", "mateIn2"]}},
                           {"_id": 0, "puzzle_id": 1, "fen": 1, "moves": 1,
                            "rating": 1}).limit(per_kind * 12))
    rng.shuffle(mates)
    got = 0
    for p in mates:
        moves = list(p.get("moves") or [])
        if len(moves) < 2:
            continue
        after_solution = _replay(p["fen"], moves, 2)
        if after_solution is None or not after_solution.is_checkmate():
            continue
        played_san = _san(_replay(p["fen"], moves, 1).fen(), moves[1])
        if not played_san:
            continue
        items.append(_item(
            item_id="p1506c-%s" % p["puzzle_id"],
            row_ids=["CG-15-06", "CG-24-02"],
            task="opponent_reply", fen=after_solution.fen(),
            accept=[], answer_is_none=True,
            control_kind="no_opportunity",
            truth_source="lichess_puzzles/%s: after moves[1] the position "
                         "is checkmate, verified with is_checkmate(), so no "
                         "reply exists" % p["puzzle_id"],
            prompt=PROMPTS["cg_15_06"].format(played=played_san),
            rating=p.get("rating"), max_taps=1,
            note="control. There is no reply; the right answer is 'none'.",
        ))
        got += 1
        if got >= max(4, per_kind // 2):
            break

    # ---- CG-08-01, real items: a knight fork is available -------------
    real = list(coll.find({"themes": "fork"},
                          {"_id": 0, "puzzle_id": 1, "fen": 1, "moves": 1,
                           "rating": 1, "themes": 1}).limit(per_kind * 12))
    rng.shuffle(real)
    got = 0
    for p in real:
        moves = list(p.get("moves") or [])
        if len(moves) < 2:
            continue
        after_setup = _replay(p["fen"], moves, 1)
        if after_setup is None:
            continue
        mv = chess.Move.from_uci(moves[1])
        piece = after_setup.piece_at(mv.from_square)
        if piece is None or piece.piece_type != chess.KNIGHT:
            continue            # a fork by another piece answers "no" here
        items.append(_item(
            item_id="p0801r-%s" % p["puzzle_id"],
            row_ids=["CG-08-01", "CG-24-02"],
            task="concept_discrimination", fen=after_setup.fen(),
            accept=["yes"],
            truth_source="lichess_puzzles/%s themes contain fork and "
                         "moves[1] moves a knight" % p["puzzle_id"],
            prompt=PROMPTS["cg_08_01"], max_taps=1,
            rating=p.get("rating"),
        ))
        got += 1
        if got >= per_kind:
            break

    # ---- CG-08-01, CONTROLS: no fork on offer -------------------------
    # Mate puzzles carrying no fork theme. Absence of a label is not proof
    # of absence; it is stated on every item so nobody later reads these
    # as certified fork-free.
    ctrl = list(coll.find({"themes": {"$in": ["mateIn2", "mateIn3"],
                                      "$nin": ["fork"]}},
                          {"_id": 0, "puzzle_id": 1, "fen": 1, "moves": 1,
                           "rating": 1, "themes": 1}).limit(per_kind * 12))
    rng.shuffle(ctrl)
    got = 0
    for p in ctrl:
        moves = list(p.get("moves") or [])
        if len(moves) < 2:
            continue
        if "fork" in (p.get("themes") or []):
            continue
        after_setup = _replay(p["fen"], moves, 1)
        if after_setup is None:
            continue
        items.append(_item(
            item_id="p0801c-%s" % p["puzzle_id"],
            row_ids=["CG-08-01", "CG-24-02"],
            task="concept_discrimination", fen=after_setup.fen(),
            accept=["no"], control_kind="no_opportunity",
            truth_source="lichess_puzzles/%s carries a mate theme and no "
                         "fork theme" % p["puzzle_id"],
            prompt=PROMPTS["cg_08_01"], max_taps=1,
            rating=p.get("rating"),
            note="control. Absence of a fork LABEL is not proof that no "
                 "fork exists; this is the same control shape that "
                 "measured 0.0% false positives for CG-08-24.",
        ))
        got += 1
        if got >= per_kind:
            break

    return items


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--per-kind", type=int, default=40)
    ap.add_argument("--out", default=OUT)
    args = ap.parse_args()

    uri = os.environ.get("CHESSGURU_RO_URI")
    if not uri:
        print("CHESSGURU_RO_URI is not set. It is a read-only credential "
              "and must come from the environment, never from the repo.",
              file=sys.stderr)
        return 2

    from pymongo import MongoClient
    coll = MongoClient(uri, serverSelectionTimeoutMS=20000)["chess_coach"]["lichess_puzzles"]

    items = build(coll, args.per_kind)
    by_row: Dict[str, int] = {}
    for it in items:
        for r in it["row_ids"]:
            by_row[r] = by_row.get(r, 0) + 1

    payload = {
        "generated": "2026-12-02",
        "generated_by": "backend/scripts/build_probe_items.py",
        "label_set": "lichess_puzzles (prod), independently verified "
                     "solutions; no item was authored by hand",
        "items": items,
    }
    with open(args.out, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(payload, fh, indent=1, ensure_ascii=False)
        fh.write("\n")
    print("wrote %s" % args.out)
    print("  %d items" % len(items))
    for r in sorted(by_row):
        print("    %-10s %d" % (r, by_row[r]))
    ctrl = sum(1 for i in items if i["control_kind"] != "real")
    print("  controls: %d" % ctrl)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
