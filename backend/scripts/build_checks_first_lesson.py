"""Build the "Checks first" lesson positions: data/lessons/checks_first.json.

Every chess fact in the file comes from a machine, never from a language model:
  - the list of checks: python-chess, every legal move that gives check;
  - which check wins and why: services/position_reasons (a mate, a proved fork,
    a capture that keeps its value against every reply);
  - the accept set: Stockfish, every legal move scored (multipv = all moves).

Method (a proposal, for the reviewer):
  - A position is kept only when the side to move has 2 to 5 checks, exactly
    one of them wins something a board prover can name, the engine agrees that
    check is best, and EVERY move the engine accepts is a check. Then "look at
    the checks first" is the whole lesson, not one route among many.
  - Accept set: every legal move the engine scores within ACCEPT_WINDOW_CP of
    its best move, from the student's side. A forced mate is scored above any
    material, so when the best move mates, only mating moves are accepted.

Positions: Lichess puzzle database (CC0): data/habit_positions.json and the
puzzle samples in data/lichess/ (opening tactics, endgame puzzles), plus,
with --profiles, positions from the local cohort profiles. No id, name, date or
link is written: a position's source is only "lichess" or "student_game".

Repeatable: one engine thread and a fresh hash for every position.

    python scripts/build_checks_first_lesson.py --engine <stockfish> \
        [--profiles C:/Users/.../FOUNDATION/m1/profiles] [--depth 18] [--jobs 8]
"""

from __future__ import annotations

import argparse
import glob
import hashlib
import json
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any, Dict, List, Optional

import chess
import chess.engine

BACKEND_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_DIR))

from services.position_reasons import explain_best_move, is_proved_fork, nets_at_least  # noqa: E402

OUT_PATH = BACKEND_DIR / "data" / "lessons" / "checks_first.json"
HABIT_PATH = BACKEND_DIR / "data" / "habit_positions.json"
LICHESS_SAMPLES = ((BACKEND_DIR / "data" / "lichess" / "lichess_opening_tactics.json", "families"),
                   (BACKEND_DIR / "data" / "lichess" / "lichess_endgame_puzzles.json", "types"))
ACCEPT_WINDOW_CP = 50       # method choice, for the reviewer
MIN_BEST_CP = 200           # the winning check must win at least this much
MATE_CP = 100_000
TARGETS = {"mate": 6, "fork": 10, "wins": 9}   # 25 positions; method choice
MAX_STUDENT_GAME = 8
LICHESS_RATING = (600, 1600)


def checks(board: chess.Board) -> List[chess.Move]:
    return [m for m in board.legal_moves if board.gives_check(m)]


def kind_of(board: chess.Board, move: chess.Move) -> Optional[str]:
    after = board.copy(stack=False)
    after.push(move)
    if after.is_checkmate():
        return "mate"
    if is_proved_fork(board, move):
        return "fork"
    if nets_at_least(board, move, 300):
        return "wins"
    return None


def candidate(fen: str, source: str, rating: Optional[int]) -> Optional[Dict[str, Any]]:
    try:
        board = chess.Board(fen)
    except ValueError:
        return None
    if not board.is_valid() or board.is_check():
        return None
    cs = checks(board)
    if not 2 <= len(cs) <= 5:
        return None
    winners = [(m, k) for m in cs for k in [kind_of(board, m)] if k]
    if len(winners) != 1:
        return None
    move, kind = winners[0]
    why = explain_best_move(board, move)
    if not why:
        return None
    return {"fen": board.fen(), "source": source, "rating": rating, "kind": kind,
            "winner": move.uci(), "why": why}


def gather(profiles: Optional[str]) -> List[Dict[str, Any]]:
    out: Dict[str, Dict[str, Any]] = {}
    habit = json.loads(HABIT_PATH.read_text(encoding="utf-8"))
    for pool in habit["pools"].values():
        for row in pool:
            rating = row[1]
            if not LICHESS_RATING[0] <= rating <= LICHESS_RATING[1]:
                continue
            c = candidate(row[2], "lichess", rating)
            if c:
                out.setdefault(c["fen"], c)
    # Lichess puzzle samples kept in the repo (CC0, data/lichess/README.md).
    # A puzzle's FEN is before the opponent's first move; the position to
    # solve is after it. The habit pools hold no mate among 2-5 checks; these
    # do (17 Dec: 131 mate candidates at 600-1600).
    for path, group in LICHESS_SAMPLES:
        data = json.loads(path.read_text(encoding="utf-8"))
        for row in data[group]:
            for s in row.get("sample") or []:
                rating = s.get("rating") or 0
                if not LICHESS_RATING[0] <= rating <= LICHESS_RATING[1] or not s.get("moves"):
                    continue
                board = chess.Board(s["fen"])
                board.push_uci(s["moves"][0])
                c = candidate(board.fen(), "lichess", rating)
                if c:
                    out.setdefault(c["fen"], c)
    if profiles:
        for path in sorted(glob.glob(str(Path(profiles) / "S*.json"))):
            data = json.loads(Path(path).read_text(encoding="utf-8"))
            stack = [data]
            while stack:
                x = stack.pop()
                if isinstance(x, dict):
                    if isinstance(x.get("fen"), str):
                        c = candidate(x["fen"], "student_game", None)
                        if c:
                            out.setdefault(c["fen"], c)
                    stack.extend(x.values())
                elif isinstance(x, list):
                    stack.extend(x)
    return sorted(out.values(), key=lambda c: c["fen"])


def _cp(score: chess.engine.PovScore, color: chess.Color) -> int:
    return score.pov(color).score(mate_score=MATE_CP)


def engine_check_chunk(args) -> List[Optional[Dict[str, Any]]]:
    """One worker's share: one engine, opened here and quit here. A worker
    that kept its engine open never exited, so the pool waited for it
    forever after every position was done (17 Dec: 90 minutes, engines idle)."""
    cands, engine_path, depth = args
    engine = chess.engine.SimpleEngine.popen_uci([engine_path], timeout=120)
    try:
        engine.configure({"Threads": 1, "Hash": 64})
        return [engine_check(engine, c, depth) for c in cands]
    finally:
        engine.quit()


def engine_check(engine, cand: Dict[str, Any], depth: int) -> Optional[Dict[str, Any]]:
    board = chess.Board(cand["fen"])
    me = board.turn
    # A new game id clears the hash per position, so the result is the same
    # whichever worker checks it.
    infos = engine.analyse(board, chess.engine.Limit(depth=depth),
                           multipv=board.legal_moves.count(), game=cand["fen"])
    scored = {}
    for info in infos:
        if info.get("pv"):
            scored[info["pv"][0].uci()] = _cp(info["score"], me)
    if len(scored) != board.legal_moves.count():
        return None
    best = max(scored.values())
    if best < MIN_BEST_CP:
        return None
    accept = sorted(u for u, s in scored.items() if s >= best - ACCEPT_WINDOW_CP)
    check_ucis = sorted(m.uci() for m in checks(board))
    if cand["winner"] not in accept or not set(accept) <= set(check_ucis):
        return None
    # The board promotes to a queen; an accepted under-promotion could not be played.
    if any(len(u) == 5 and u[4] != "q" for u in accept):
        return None
    return {**cand, "accept": accept, "checks": check_ucis,
            "engine": {u: scored[u] for u in check_ucis}, "best_cp": best}


def pick(checked: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    chosen: List[Dict[str, Any]] = []
    own = [c for c in checked if c["source"] == "student_game"][:MAX_STUDENT_GAME]
    for kind, n in TARGETS.items():
        mine = [c for c in own if c["kind"] == kind]
        rest = sorted((c for c in checked if c["source"] == "lichess" and c["kind"] == kind),
                      key=lambda c: (c["rating"], c["fen"]))
        # Spread the Lichess ones across the rating range, easiest first.
        need = max(0, n - len(mine))
        step = max(1, len(rest) // max(1, need)) if need else 1
        chosen += mine[:n] + rest[::step][:need]
    order = {"mate": 0, "fork": 1, "wins": 2}
    return sorted(chosen, key=lambda c: (c["rating"] or 1000, order[c["kind"]], c["fen"]))


def public_position(i: int, c: Dict[str, Any]) -> Dict[str, Any]:
    board = chess.Board(c["fen"])
    return {
        "id": f"cf{i + 1:02d}",
        "fen": c["fen"],
        "source": c["source"],
        "kind": c["kind"],
        "checks": [{"uci": u, "san": board.san(chess.Move.from_uci(u)), "engine_cp": c["engine"][u]}
                   for u in c["checks"]],
        "accept": c["accept"],
        "answer": {"uci": c["winner"], "san": board.san(chess.Move.from_uci(c["winner"]))},
        "why": c["why"],
    }


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--engine", required=True)
    p.add_argument("--profiles")
    p.add_argument("--depth", type=int, default=18)
    p.add_argument("--jobs", type=int, default=8)
    p.add_argument("--max-candidates", type=int, default=200)
    a = p.parse_args()

    cands = gather(a.profiles)
    own = [c for c in cands if c["source"] == "student_game"]
    lich = [c for c in cands if c["source"] == "lichess"]
    # Engine time is the cost: every student-game candidate, then an even
    # spread of the Lichess ones per kind.
    pool = list(own)
    per_kind = max(1, (a.max_candidates - len(own)) // 3)
    for kind in TARGETS:
        rows = sorted((c for c in lich if c["kind"] == kind), key=lambda c: (c["rating"], c["fen"]))
        step = max(1, len(rows) // per_kind)
        pool += rows[::step][:per_kind]
    print(f"candidates {len(cands)} (student games {len(own)}); engine-checking {len(pool)}", flush=True)
    jobs = max(1, min(a.jobs, len(pool)))
    chunks = [pool[i::jobs] for i in range(jobs)]
    with ProcessPoolExecutor(max_workers=jobs) as ex:
        results = list(ex.map(engine_check_chunk, [(ch, a.engine, a.depth) for ch in chunks]))
    # Back in the pool's order: position i is chunk i % jobs, place i // jobs.
    checked = [r for r in (results[i % jobs][i // jobs] for i in range(len(pool))) if r]
    print(f"passed the engine {len(checked)}", flush=True)
    chosen = pick(checked)
    positions = [public_position(i, c) for i, c in enumerate(chosen)]
    body = {"positions": positions}
    lesson = {
        "lesson": "checks_first",
        "topic_key": "lesson:checks_first",
        "built_by": "scripts/build_checks_first_lesson.py",
        "engine": "Stockfish 17.1", "depth": a.depth, "threads": 1,
        "method_choices": {
            "accept_window_cp": ACCEPT_WINDOW_CP,
            "min_best_cp": MIN_BEST_CP,
            "only_checks_accepted": True,
            "promotion_tap": "a pawn move that promotes with check is one tap (the board promotes to a queen)",
        },
        "content_hash": hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()[:16],
        **body,
    }
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps(lesson, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    from collections import Counter
    print("wrote", OUT_PATH, len(positions), Counter(p["kind"] for p in positions),
          Counter(p["source"] for p in positions))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
