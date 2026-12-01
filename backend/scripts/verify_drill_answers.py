"""Ask the engine which moves actually answer a drill position, and whether
the position is worth asking at all.

docs/pin_skewer_drill_scope.md, and the 2026-12-01 repair in
docs/drill_lesson_scope.md.

WHY THIS EXISTS. Mohit played the find-a-skewer drill on a position from his
own game and asked whether the stored answer was the only move. It was not.
On that board, `r2qkbnr/ppp2pp1/3p3p/4p3/2BnP1b1/P1NP1N2/1PP2PPP/R1BQK2R w`,
Stockfish rates the stored answer Be3 at +12 and h3 at +7 -- the same move in
quality terms at depth 24 -- and the grader accepted exactly 1 of the 39 legal
moves. The position is dead equal and nothing is winnable; it was never a fair
question.

TWO FIELDS, TWO DIFFERENT JOBS.

  drill_alt_uci       every move that ANSWERS the printed question: near best
                      AND makes the motif AND does not hand over material. The
                      grader accepts any of them. This is the question the card
                      asks, so a near-best move that does NOT make the motif is
                      deliberately NOT in here -- accepting h3 as an answer to
                      "find the move that attacks the line" would be the
                      printed-question-against-the-grader fault read backwards.

  drill_serve_gap_cp  how much better the best answer is than the best move
                      that is NOT an answer. This is the SERVE gate. When it is
                      small there is nothing to learn from finding the motif,
                      because a player who never saw the line does just as well.
                      The Be3 position scores 5 here and should never be served.

LICHESS IS NOT VERIFIED HERE, on purpose. A Lichess puzzle is generated with a
uniquely winning line that their own solver checked, so the serve gate is built
into it. That is 60,236 of the tagged rows and about 17 core-hours we do not
need to spend. The 13,602 community rows have no such guarantee: they are
positions out of real games, and most of them are quiet.

Safe by default: prints ROWS, writes nothing without --apply, idempotent.

    python scripts/verify_drill_answers.py --limit 50
    python scripts/verify_drill_answers.py --apply
"""
from __future__ import annotations

import argparse
import asyncio
import collections
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

import chess  # noqa: E402
import chess.engine  # noqa: E402
from motor.motor_asyncio import AsyncIOMotorClient  # noqa: E402
from pymongo import UpdateOne  # noqa: E402

from services.motif_alignment import alignment_after  # noqa: E402

# Pinned so a re-run is comparable to the measurement the thresholds came from
# (scratchpad measure_drill_gap.py, 2026-12-01). Changing either of these
# changes every stored number and they must be re-measured together.
DEPTH = 18
MULTIPV = 10
ENGINE_PATH = os.environ.get("STOCKFISH_AVX2_PATH", "/usr/local/bin/stockfish-avx2")

# The gate and the margin live in the service that READS them, not here.
# Two copies of a threshold is two thresholds. See the reasoning there.
from services.motif_drill_service import (  # noqa: E402
    ACCEPT_MARGIN_CP, SERVE_GATE_CP, _hands_over_material)

assert ACCEPT_MARGIN_CP <= SERVE_GATE_CP, (
    "an accepted move must beat every rejected one")

VERIFY_VERSION = 1
# Each pool names the player a position came from differently; the drill
# service has the same pair in SOURCES.
COLLECTIONS = (("community_training_positions", "source_user_id"),
               ("community_puzzles", "shared_by"))
WANTED = ("pin", "skewer")
BATCH = 200


def judge(board: chess.Board, fen: str, motif: str, answer: str, scored):
    """The accepted set and the serve gap for one position."""
    best_cp = scored[0][1]
    accepted = []
    for uci, cp in scored:
        if best_cp - cp > ACCEPT_MARGIN_CP:
            continue
        if alignment_after(fen, uci) != motif:
            continue
        if _hands_over_material(fen, uci):
            continue
        accepted.append(uci)
    # The stored answer is the move the gate measured the weakness on. If the
    # engine still rates it inside the margin it belongs in the set even when
    # multipv did not surface it.
    if answer and answer not in accepted:
        for uci, cp in scored:
            if uci == answer and best_cp - cp <= ACCEPT_MARGIN_CP:
                accepted.append(answer)
                break
    outside = [cp for uci, cp in scored if uci not in accepted]
    # No move outside the set inside our window means the window did not reach
    # far enough to measure a gap. Recorded as None, never as a big number.
    gap = (best_cp - max(outside)) if outside else None
    return accepted, gap


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--limit", type=int, default=0, help="0 = every row")
    ap.add_argument("--motif", choices=WANTED, default=None)
    ap.add_argument("--user", default=None,
                    help="only this player’s own positions, which the drill "
                         "serves first, so the fix reaches him before the "
                         "full pass finishes")
    args = ap.parse_args()

    client = AsyncIOMotorClient(os.environ["MONGO_URL"])
    db = client[os.environ.get("DB_NAME", "chess_coach")]
    engine = chess.engine.SimpleEngine.popen_uci(ENGINE_PATH)
    engine.configure({"Threads": 1, "Hash": 128})

    motifs = (args.motif,) if args.motif else WANTED
    seen = 0
    tally = collections.Counter()
    gaps = []
    started = time.time()

    try:
        for collection, owner_field in COLLECTIONS:
            for motif in motifs:
                pending = []
                selector = {"drill_motif": motif}
                if args.user:
                    selector[owner_field] = args.user
                cursor = db[collection].find(
                    selector,
                    {"fen": 1, "drill_fen": 1, "drill_answer_uci": 1, "best_move_uci": 1},
                )
                async for doc in cursor:
                    if args.limit and seen >= args.limit:
                        break
                    fen = doc.get("drill_fen") or doc.get("fen")
                    answer = str(doc.get("drill_answer_uci") or doc.get("best_move_uci") or "")
                    if not fen:
                        tally["no fen"] += 1
                        continue
                    try:
                        board = chess.Board(fen)
                    except Exception:
                        tally["bad fen"] += 1
                        continue
                    if not board.legal_moves:
                        tally["no legal moves"] += 1
                        continue
                    try:
                        info = engine.analyse(board, chess.engine.Limit(depth=DEPTH),
                                              multipv=MULTIPV)
                    except Exception:
                        tally["engine refused"] += 1
                        continue
                    pov = board.turn
                    scored = [(pv["pv"][0].uci(), pv["score"].pov(pov).score(mate_score=100000))
                              for pv in info if pv.get("pv")]
                    if not scored:
                        tally["no pv"] += 1
                        continue

                    seen += 1
                    accepted, gap = judge(board, fen, motif, answer, scored)
                    if gap is not None:
                        gaps.append(gap)
                    servable = gap is not None and gap >= SERVE_GATE_CP and bool(accepted)
                    tally["servable" if servable else "below the gate"] += 1

                    if seen <= 20:
                        names = []
                        for uci in accepted[:4]:
                            try:
                                names.append(board.san(chess.Move.from_uci(uci)))
                            except Exception:
                                names.append(uci)
                        print(f"  {motif:7} gap {str(gap):>6}cp  "
                              f"{'SERVE' if servable else 'drop '}  "
                              f"accepts {names or '-'}")

                    pending.append(UpdateOne(
                        {"_id": doc["_id"]},
                        {"$set": {
                            "drill_alt_uci": accepted,
                            "drill_serve_gap_cp": gap,
                            "drill_verify_version": VERIFY_VERSION,
                            "drill_verified_at": datetime.now(timezone.utc),
                        }},
                    ))
                    if args.apply and len(pending) >= BATCH:
                        await db[collection].bulk_write(pending, ordered=False)
                        pending = []
                if args.apply and pending:
                    await db[collection].bulk_write(pending, ordered=False)
    finally:
        engine.quit()

    took = time.time() - started
    print()
    print(f"measured {seen} positions in {took:.0f}s "
          f"({took / max(1, seen):.2f}s each), depth {DEPTH} multipv {MULTIPV}")
    for key, n in tally.most_common():
        print(f"   {key:18} {n}")
    if gaps:
        gaps.sort()
        q = lambda p: gaps[min(len(gaps) - 1, int(p * len(gaps)))]
        print(f"   serve gap cp: p10 {q(.10)}  median {q(.50)}  p90 {q(.90)}")
    print("DRY RUN - nothing written. Re-run with --apply." if not args.apply
          else "WRITTEN.")


if __name__ == "__main__":
    asyncio.run(main())
