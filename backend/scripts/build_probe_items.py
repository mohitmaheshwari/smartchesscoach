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
    "cg_09_01": "Can you checkmate in one move here?",
    "cg_08_25": "Can you take one of their pieces for free here?",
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
        # No "#" in the prompt: "You played Qxg2#" told him the answer
        # (S11, 17 Dec). Seeing that it is mate IS the question.
        played_san = played_san.rstrip("#")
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


# ---- The other "notice" questions: mate in one, a free piece -------------
# Added 2026-12-14. Every knight-fork question was the only kind a beginner
# met, twice. Each kind here is Yes/No and, unlike the fork controls above,
# its "No" is PROVED on the board, not inferred from a missing label:
#   CG-09-01  yes = Lichess's own move mates (mating_moves);   no = no legal move mates.
#   CG-08-25  yes = Lichess's own move takes a knight or bigger and keeps its
#             whole worth against every reply (free_piece_captures);
#             no  = no capture at all keeps even a pawn (nothing_to_take).
# Same search for both sides of each question, so a "No" is never a hidden yes.
NOTICE_BANDS = ((600, 800), (800, 1000), (1000, 1200), (1200, 1400), (1400, 1700))


def _band(rating: Any) -> Optional[int]:
    for k, (lo, hi) in enumerate(NOTICE_BANDS):
        if isinstance(rating, int) and lo <= rating < hi:
            return k
    return None


def build_notice_kinds(rows, per_kind: int, seed: int = 11) -> List[Dict[str, Any]]:
    """rows: puzzle dicts {puzzle_id, fen, moves, rating, themes}, from
    lichess_puzzles or the public Lichess file (the same CC0 data)."""
    if HERE not in sys.path:
        sys.path.insert(0, HERE)
    from services.position_reasons import (free_piece_captures, mating_moves,
                                           nothing_to_take)
    rng = random.Random(seed)
    per_band = max(1, per_kind // len(NOTICE_BANDS))

    def setup(p):
        moves = list(p.get("moves") or [])
        if len(moves) < 2:
            return None, None
        board = _replay(p["fen"], moves, 1)
        if board is None:
            return None, None
        try:
            sol = chess.Move.from_uci(moves[1])
        except Exception:
            return None, None
        return (board, sol) if sol in board.legal_moves else (None, None)

    def mate_yes(p):
        board, sol = setup(p)
        return (board, sol) if board is not None and sol in mating_moves(board) else None

    def mate_no(p):
        board, _ = setup(p)
        return (board, None) if board is not None and not mating_moves(board) else None

    def free_yes(p):
        board, sol = setup(p)
        return (board, sol) if board is not None and sol in free_piece_captures(board) else None

    def free_no(p):
        board, _ = setup(p)
        if board is None or not any(board.is_capture(m) for m in board.legal_moves):
            return None     # nothing to capture at all is too easy a "No"
        return (board, None) if nothing_to_take(board) else None

    kinds = (
        ("p0901r", "CG-09-01", "cg_09_01", "real", lambda t: "mateIn1" in t, mate_yes,
         "lichess_puzzles/%s moves[1] is checkmate, verified with is_checkmate()"),
        # mateIn2 without mateIn1: a mate is near, just not in one.
        ("p0901c", "CG-09-01", "cg_09_01", "no_opportunity",
         lambda t: "mateIn2" in t and "mateIn1" not in t, mate_no,
         "lichess_puzzles/%s: every legal move tried, none is checkmate"),
        ("p0825r", "CG-08-25", "cg_08_25", "real", lambda t: "hangingPiece" in t, free_yes,
         "lichess_puzzles/%s moves[1] takes a knight or bigger and keeps its whole "
         "worth against every reply (position_reasons.free_piece_captures)"),
        ("p0825c", "CG-08-25", "cg_08_25", "no_opportunity",
         lambda t: "hangingPiece" not in t and ("defensiveMove" in t or "quietMove" in t), free_no,
         "lichess_puzzles/%s: every capture tried, none keeps even a pawn against "
         "every reply (position_reasons.nothing_to_take)"),
    )
    buckets: Dict[tuple, List[Dict[str, Any]]] = {}
    for p in rows:
        b = _band(p.get("rating"))
        if b is None:
            continue
        themes = p.get("themes") or []
        for kind in kinds:
            if kind[4](themes):
                buckets.setdefault((kind[0], b), []).append(p)
    items: List[Dict[str, Any]] = []
    for prefix, row_id, prompt, control, _match, prove, source in kinds:
        for b in range(len(NOTICE_BANDS)):
            pool = buckets.get((prefix, b), [])
            rng.shuffle(pool)
            got = 0
            for p in pool:
                proved = prove(p)
                if proved is None:
                    continue
                board, sol = proved
                yes = control == "real"
                item = _item(
                    item_id="%s-%s" % (prefix, p["puzzle_id"]),
                    row_ids=[row_id, "CG-24-02"],
                    task="concept_discrimination", fen=board.fen(),
                    accept=["yes" if yes else "no"], control_kind=control,
                    truth_source=source % p["puzzle_id"],
                    prompt=PROMPTS[prompt], max_taps=1, rating=p.get("rating"),
                )
                if yes:
                    item["solution_uci"] = sol.uci()
                items.append(item)
                got += 1
                if got >= per_band:
                    break
    return items


def read_lichess_csv(path: str, max_rating: int = 1700):
    """The public Lichess puzzle file (database.lichess.org, CC0), plain CSV
    or .zst. Only the columns build_notice_kinds reads."""
    import csv
    import io
    if path.endswith(".zst"):
        import zstandard
        fh = io.TextIOWrapper(zstandard.ZstdDecompressor().stream_reader(open(path, "rb")),
                              encoding="utf-8")
    else:
        fh = open(path, encoding="utf-8")
    with fh:
        for r in csv.DictReader(fh):
            try:
                rating = int(r["Rating"])
            except (KeyError, ValueError):
                continue
            if rating >= max_rating:
                continue
            yield {"puzzle_id": r["PuzzleId"], "fen": r["FEN"], "moves": r["Moves"].split(),
                   "rating": rating, "themes": r["Themes"].split()}


# "What will they play?" for students below 900 (release 150): puzzles rated 600-850, each read
# on the board by hand before it was let in. In a reply the student's natural move was the mistake
# and exactly one answer is right; in a checkmate his own move ended the game.
REPLY_IDS = """
    1IQ7h 1cMkM 0yrTP 0jeJV 0GcmE 1ST7N 0GyOM 1p8id 1rOFB 1GDM1 24LC7 2MMZS 2MAYt 0C50G 1RXy4
    0NJhw 2ABX5 0kSI5 2Bwtw 1bfPO 250Vr 1WURY 0obvo 1q6vx 1Sm1g 27kXW 1uXWo 27dXm 1zfxM 21YNJ
    1ne0D 0iO8I 2DbYP 1IEuj 109kF 1Tkhb 0lDcL 2DNpX 26Aol 0VKtX
""".split()
REPLY_MATE_IDS = """
    0xvWr 080wN 00LWa 0colD 1UCzJ 1bSK2 0vKLk 0ILcO 1qNXU 1oJUz 1CFXH 019i4 22AgA 25aBz 20zyL
    20vwL 27HR4 1HUGw 0lrfj 20oI4
""".split()


REPLY_SOURCE = ("the 600-850 rated opponent_reply items: the public Lichess puzzle file (database.lichess.org, "
                "CC0); each position read by hand, see build_reply_items")


def build_reply_items(rows) -> List[Dict[str, Any]]:
    """The items of REPLY_IDS and REPLY_MATE_IDS from the public Lichess file's rows."""
    want = set(REPLY_IDS) | set(REPLY_MATE_IDS)
    by_id = {r["puzzle_id"]: r for r in rows if r["puzzle_id"] in want}
    missing = want - set(by_id)
    if missing:
        raise ValueError("not in the file: %s" % ", ".join(sorted(missing)))

    def item(pid: str, plies: int) -> Dict[str, Any]:
        """The position after `plies` of the puzzle's moves; his move is the last of them."""
        p = by_id[pid]
        board = chess.Board(p["fen"])
        for u in p["moves"][:plies - 1]:
            board.push_uci(u)
        mine = chess.Move.from_uci(p["moves"][plies - 1])
        said = board.san(mine).rstrip("#")          # "#" would give a checkmate away
        board.push(mine)
        common = {"required_classes": [], "class_of_move": {}, "imposed_time_s": None,
                  "row_ids": ["CG-15-06", "CG-24-02"], "task": "opponent_reply", "fen": board.fen(),
                  "prompt": "You played %s. What is the opponent's strongest reply?" % said,
                  "rating": p["rating"], "context_move": mine.uci()}
        if plies == 2:
            if not board.is_checkmate():
                raise ValueError("%s is not checkmate" % pid)
            return {"control_kind": "no_opportunity", "accept": [], "answer_is_none": True, "max_taps": 1,
                    "note": "control. There is no reply; the right answer is 'none'.",
                    "item_id": "p1506c-" + pid,
                    "truth_source": "lichess_puzzles/%s: after moves[1] the position is checkmate, verified "
                                    "with is_checkmate(), so no reply exists" % pid, **common}
        reply = chess.Move.from_uci(p["moves"][1])
        return {"control_kind": "real", "accept": [reply.uci(), board.san(reply)], "answer_is_none": False,
                "max_taps": 2, "note": "the student's natural move is the mistake; the side to move is the opponent",
                "item_id": "p1506-" + pid,
                "truth_source": "lichess_puzzles/%s moves[1], the reply that punishes moves[0]" % pid, **common}

    return [item(i, 1) for i in REPLY_IDS] + [item(i, 2) for i in REPLY_MATE_IDS]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--per-kind", type=int, default=40)
    ap.add_argument("--out", default=OUT)
    ap.add_argument("--add-replies", metavar="LICHESS_CSV",
                    help="append the 600-850 rated 'What will they play?' items of REPLY_IDS")
    ap.add_argument("--add-notice-kinds", metavar="LICHESS_CSV",
                    help="append the mate-in-one and free-piece notice items, "
                         "built from the public Lichess puzzle file, to the "
                         "existing bank; nothing else in it changes")
    ap.add_argument("--notice-per-kind", type=int, default=30)
    args = ap.parse_args()

    if args.add_replies:
        with open(args.out, encoding="utf-8") as fh:
            payload = json.load(fh)
        added = build_reply_items(read_lichess_csv(args.add_replies))
        new = {i["item_id"] for i in added}
        payload["items"] = [i for i in payload["items"] if i["item_id"] not in new] + added
        payload["reply_source"] = REPLY_SOURCE
        with open(args.out, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(payload, fh, indent=1, ensure_ascii=False)
            fh.write("\n")
        print("added", len(added))
        return 0

    if args.add_notice_kinds:
        with open(args.out, encoding="utf-8") as fh:
            payload = json.load(fh)
        keep = [i for i in payload["items"]
                if not i["item_id"].startswith(("p0901", "p0825"))]
        added = build_notice_kinds(read_lichess_csv(args.add_notice_kinds),
                                   args.notice_per_kind)
        payload["items"] = keep + added
        payload["notice_kinds_source"] = (
            "mate-in-one and free-piece items: the public Lichess puzzle file "
            "(database.lichess.org, CC0), the same data as lichess_puzzles; "
            "each yes and each no proved on the board, see build_notice_kinds")
        with open(args.out, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(payload, fh, indent=1, ensure_ascii=False)
            fh.write("\n")
        from collections import Counter
        print("added", len(added), dict(Counter(i["item_id"][:6] for i in added)))
        return 0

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
