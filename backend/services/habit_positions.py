"""Fresh positions from real games for the First Steps thinking habits.

chessguru_tasks/CURRICULUM/week_two_proposal.md, approved by the coordinator
14 Dec 2026. A habit's look back used its class's one recall item, so the
second look back showed the same position again: that tests the answer, not
the habit. These positions come from the Lichess puzzle set (real games,
public CC0 data) and are graded by the class engine's own goals.

The checks run OFFLINE (scripts/build_habit_positions.py) and the passing
positions are kept in data/habit_positions.json. A request only picks one he
has not seen from that file: no board scan, no engine, no database read.

Pools and the checks each position passed, on the student's position (after
Lichess's setup move), with Lichess's solution as the engine-endorsed move:

  win_free  ("Look for captures", "Pieces with no protector")
            not in check; some capture takes a knight, bishop, rook or queen
            that cannot be taken back; Lichess's move is one; it is the ONLY one, a take-back
            included; it is not mate (the lesson there is mate); it is not a
            take-back on the square they just took on (an exchange, not a
            piece with no protector).
  save      ("What is attacked?")
            not in check; their setup move newly leaves a knight, bishop, rook
            or queen of his takeable for free; Lichess's move is quiet (no
            capture, no check), moves or protects that piece, and leaves
            nothing of his takeable for free; it is the ONLY such move.

"Only one" matters because the class grades by the goal (any move meeting it
is right): with one, the rule and the engine agree on every answer.
"""
from __future__ import annotations

import json
import random
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

import chess

DATA = Path(__file__).resolve().parent.parent / "data" / "habit_positions.json"

# Which pool each habit class looks back with. "Before every move" asks all
# three questions, so it draws from both. Classes not listed keep their one
# recall item (one look back only).
POOLS_FOR_CLASS = {
    "captures": ("win_free",),
    "loose_pieces": ("win_free",),
    "threats": ("save",),
    "before_you_move": ("win_free", "save"),
}
# Practice on real games, the day after a habit class is passed
# (CURRICULUM/habit_practice_scope.md, coordinator 14 Dec: start with three,
# measure finishes after release). This many wrong first answers or more
# means it slipped: the look back comes first.
PRACTICE_COUNT = 3
PRACTICE_SLIP_WRONG = 2
NUMBER_WORDS = {0: "none", 1: "one", 2: "two", 3: "three", 4: "four", 5: "five", 6: "six"}
# Positions from this far below his rating up to this far above.
BELOW, ABOVE = 300, 100
FLOOR = 400
PIECES = (chess.KNIGHT, chess.BISHOP, chess.ROOK, chess.QUEEN)
NEAREST = 5

WORDS = {
    "win_free": {"say": "One position from a real game.", "sub": "There is a piece you can win for free. Find it."},
    "save": {"say": "One position from a real game.", "sub": "After their last move, a piece of yours is in danger. Keep it safe."},
}


# --------------------------------------------------------------------------
# The checks (used by the offline build and by the tests)
# --------------------------------------------------------------------------
def student_position(fen: str, moves: Sequence[str]) -> Tuple[chess.Board, chess.Move, chess.Board, chess.Move]:
    """(before, setup move, his position, Lichess's answer)."""
    before = chess.Board(fen)
    setup = chess.Move.from_uci(moves[0])
    board = before.copy(stack=False)
    board.push(setup)
    return before, setup, board, chess.Move.from_uci(moves[1])


def passes_win_free(before: chess.Board, setup: chess.Move, board: chess.Board, sol: chess.Move) -> bool:
    from services import first_steps as fs

    if board.is_check() or sol not in board.legal_moves:
        return False
    after = board.copy(stack=False)
    after.push(sol)
    if after.is_checkmate():
        return False
    if before.is_capture(setup) and sol.to_square == setup.to_square:
        return False
    # Every free capture counts, a take-back too: the class grades any of
    # them right, so there must be exactly one for its words to fit.
    hits = [m for m in board.legal_moves if board.is_capture(m) and fs._is_free_capture(board, m)]
    if hits != [sol] or not fs._meets_goal(board, sol, "win_free"):
        return False
    # "There is a piece you can win for free": to a beginner a pawn is not a piece.
    taken = board.piece_at(sol.to_square)
    return bool(taken) and taken.piece_type in PIECES


def threatened(before: chess.Board, board: chess.Board) -> List[int]:
    """His knights, bishops, rooks and queens that their move left takeable for free."""
    from services import first_steps as fs

    me = board.turn
    return [sq for sq, p in board.piece_map().items()
            if p.color == me and p.piece_type in PIECES
            and fs.is_hanging(board, sq) and not (before.piece_at(sq) == p and fs.is_hanging(before, sq))]


def passes_save(before: chess.Board, setup: chess.Move, board: chess.Board, sol: chess.Move) -> bool:
    from services import first_steps as fs

    if board.is_check() or sol not in board.legal_moves or board.is_capture(sol) or board.gives_check(sol):
        return False
    hit = threatened(before, board)
    if not hit:
        return False
    after = board.copy(stack=False)
    after.push(sol)
    about_it = sol.from_square in hit or any(fs.is_defended(after, sq) for sq in hit)
    if not (about_it and fs._meets_goal(board, sol, "save")):
        return False
    return not any(m != sol and fs._meets_goal(board, m, "save") for m in board.legal_moves)


CHECKS = {"win_free": passes_win_free, "save": passes_save}


# --------------------------------------------------------------------------
# Serving
# --------------------------------------------------------------------------
@lru_cache(maxsize=1)
def pools() -> Dict[str, List[Tuple[str, int, str, str, str]]]:
    """pool -> [(puzzle id, rating, his position's FEN, answer uci, the
    square their last move went to)]."""
    if not DATA.exists():
        return {}
    raw = json.loads(DATA.read_text(encoding="utf-8"))
    return {k: [tuple(r) for r in v] for k, v in (raw.get("pools") or {}).items()}


def item_id(pool: str, puzzle_id: str) -> str:
    return f"real-{pool}-{puzzle_id}"


def parse_item_id(iid: Any) -> Optional[Tuple[str, str]]:
    parts = str(iid or "").split("-", 2)
    if len(parts) == 3 and parts[0] == "real" and parts[1] in CHECKS:
        return parts[1], parts[2]
    return None


def item(pool: str, row: Sequence[Any]) -> Dict[str, Any]:
    """A First Steps move_goal item for one stored position. Its words come
    from the board: the piece won, or the piece kept safe."""
    pid, fen, uci, last = row[0], row[2], row[3], row[4]
    board = chess.Board(fen)
    move = chess.Move.from_uci(uci)
    if pool == "win_free":
        taken = board.piece_at(move.to_square)
        right = (f"Free. The {chess.piece_name(taken.piece_type)} on {chess.square_name(move.to_square)} "
                 f"had no protector.")
    else:
        # "In danger", not "free": a protected rook a bishop attacks is lost
        # in a bad trade, not for nothing (is_hanging counts both).
        right = "Safe. Nothing of yours is in danger now."
    out = {"id": item_id(pool, pid), "part": "Look back", "kind": "move_goal", "goal": pool, "fen": fen,
           **WORDS[pool], "right": right, "flip": board.turn == chess.BLACK,
           "source": {"kind": "lichess_puzzle", "id": pid}}
    if pool == "save":
        # The piece that just moved: where to start looking. Not the answer.
        out["marks"] = [last]
    return out


def item_by_id(iid: Any) -> Optional[Dict[str, Any]]:
    parsed = parse_item_id(iid)
    if not parsed:
        return None
    pool, pid = parsed
    for row in pools().get(pool, ()):
        if row[0] == pid:
            return item(pool, row)
    return None


def belongs(class_id: str, iid: Any) -> bool:
    parsed = parse_item_id(iid)
    return bool(parsed) and parsed[0] in POOLS_FOR_CLASS.get(class_id, ()) and item_by_id(iid) is not None


def has_positions(class_id: str) -> bool:
    return any(pools().get(p) for p in POOLS_FOR_CLASS.get(class_id, ()))


def pick_many(class_id: str, rating: Optional[int], seen: Iterable[str], count: int,
              rng: Optional[random.Random] = None) -> List[Dict[str, Any]]:
    """Up to `count` different positions he has not seen."""
    seen, out = set(seen), []
    for _ in range(count):
        it = pick(class_id, rating, seen, rng)
        if not it:
            break
        out.append(it)
        seen.add(it["id"])
    return out


def pick(class_id: str, rating: Optional[int], seen: Iterable[str],
         rng: Optional[random.Random] = None) -> Optional[Dict[str, Any]]:
    """One position for this habit he has not seen, near his level; None when
    the class has no pool or nothing is left (the caller falls back to the
    class's recall item)."""
    names = POOLS_FOR_CLASS.get(class_id)
    if not names:
        return None
    seen = set(seen)
    level = int(rating or 800)
    low, high = max(FLOOR, level - BELOW), level + ABOVE
    rng = rng or random.Random()
    for pool in rng.sample(list(names), len(names)):
        unseen = [r for r in pools().get(pool, ()) if item_id(pool, r[0]) not in seen]
        rows = [r for r in unseen if low <= r[1] <= high]
        if not rows:
            # Nothing near his level left: the closest few, never just any.
            rows = sorted(unseen, key=lambda r: (abs(r[1] - level), r[0]))[:NEAREST]
        if rows:
            return item(pool, rng.choice(rows))
    return None
