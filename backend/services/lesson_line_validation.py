"""Check every authored lesson line against the board and the engine.

Two sources of authored lines (the two the app serves):

  data/traps.json                       trap lines, served two ways by
                                        trick_library_service: "execution" (the
                                        student plays the trap side from move 1)
                                        and "avoidance" (the student plays the
                                        victim after the defense setup)
  data/coaching/endgame_theory_tree.json   the endgame lessons Play with Coach
                                        serves: one authored move per position

Rules (Milestone 1, Step 3b):

  * every move is legal;
  * every student move is within 50 cp of the engine's best, or, in an
    endgame, keeps the result (win stays win, draw stays draw);
  * every opponent reply is the engine's choice (within the same 50 cp, or in
    an endgame it gives away no result), or the lesson explains that step.

The engine is the judge; prose is never read for chess truth.  An
"explained" opponent deviation is not a pass on its own: it is listed so a
person can read the explanation against the position.

No tablebase is available locally, so an endgame "result" is the engine's
verdict: mate found, or a clear score.  Positions the engine scores in the
grey zone are reported as "unclear", never as passes.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

import chess
import chess.engine

BACKEND_DIR = Path(__file__).resolve().parent.parent
TRAPS_PATH = BACKEND_DIR / "data" / "traps.json"
THEORY_TREE_PATH = BACKEND_DIR / "data" / "coaching" / "endgame_theory_tree.json"
EVIDENCE_PATH = BACKEND_DIR / "data" / "lesson_line_evidence.json"

START_FEN = chess.STARTING_FEN
MAX_STUDENT_LOSS_CP = 50
MAX_REPLY_LOSS_CP = 50
MATE_SCORE = 100_000
WIN_CP = 300     # at or above: the engine calls it won
DRAW_CP = 100    # at or below in size: the engine calls it level


@dataclass
class LessonLine:
    source: str                 # traps | theory_tree
    key: str                    # lesson id, plus ":execution" / ":avoidance" for traps
    start_fen: str
    moves: List[str]            # SAN, in order
    student_color: str          # "white" | "black"
    graded_from: int            # index of the first move the lesson grades
    explanations: Dict[int, str] = field(default_factory=dict)
    line_from: int = 0          # traps: index where the trap line starts (before it: setup)
    endgame: bool = False       # grade by result, not only by cp
    expected_result: Optional[str] = None   # theory tree only
    served: Optional[bool] = None           # does the app serve it today (None = not checked)

    def line_hash(self) -> str:
        payload = json.dumps(
            [self.start_fen, self.moves, self.student_color, self.graded_from],
            separators=(",", ":"),
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


# --------------------------------------------------------------------------
# Reading the three sources
# --------------------------------------------------------------------------

def _load(path: Path) -> Any:
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def _step_moves(steps: Iterable[Any]) -> List[str]:
    out = []
    for step in steps or []:
        move = step.get("move") if isinstance(step, dict) else step
        if move:
            out.append(str(move))
    return out


def _step_explanations(steps: Iterable[Any], offset: int) -> Dict[int, str]:
    out = {}
    index = offset
    for step in steps or []:
        move = step.get("move") if isinstance(step, dict) else step
        if not move:
            continue
        text = step.get("explanation") if isinstance(step, dict) else None
        if text:
            out[index] = str(text)
        index += 1
    return out


def trap_lines(path: Path = TRAPS_PATH) -> List[LessonLine]:
    """Mirror trick_library_service._execution_practice / _avoidance_practice."""
    lines = []
    for family, traps in _load(path).items():
        if str(family).startswith("_") or not isinstance(traps, list):
            continue
        for trap in traps:
            if not isinstance(trap, dict):
                continue
            name = str(trap.get("name") or "")
            ident = f"{family}/{trap.get('practice_key') or name}"
            setup = [str(m) for m in trap.get("setup_moves", [])]
            line = trap.get("trap_line") or []
            trap_for = str(trap.get("trap_color") or "")
            victim = "black" if trap_for == "white" else "white"
            lines.append(LessonLine(
                source="traps",
                key=f"{ident}:execution",
                start_fen=START_FEN,
                moves=setup + _step_moves(line),
                student_color=trap_for,
                graded_from=0,
                explanations=_step_explanations(line, len(setup)),
                line_from=len(setup),
            ))
            defense = trap.get("defense_line") or []
            if _step_moves(defense):
                dsetup = [str(m) for m in trap.get("defense_setup_moves", setup)]
                lines.append(LessonLine(
                    source="traps",
                    key=f"{ident}:avoidance",
                    start_fen=START_FEN,
                    moves=dsetup + _step_moves(defense),
                    student_color=victim,
                    graded_from=len(dsetup),
                    explanations=_step_explanations(defense, len(dsetup)),
                    line_from=len(dsetup),
                ))
    return lines


def theory_tree_lines(path: Path = THEORY_TREE_PATH) -> List[LessonLine]:
    lines = []
    for category_key, category in _load(path).items():
        if str(category_key).startswith("_") or not isinstance(category, dict):
            continue
        lessons = category.get("lessons") or {}
        items = lessons.items() if isinstance(lessons, dict) else (
            (l.get("key", str(i)), l) for i, l in enumerate(lessons))
        for lesson_key, lesson in items:
            for i, pos in enumerate(lesson.get("positions") or []):
                fen = pos["fen"]
                student = "white" if chess.Board(fen).turn == chess.WHITE else "black"
                lines.append(LessonLine(
                    source="theory_tree",
                    key=f"{category_key}/{lesson_key}#{i}",
                    start_fen=fen,
                    moves=[str(pos.get("correct_move_san") or "")],
                    student_color=student,
                    graded_from=0,
                    endgame=True,
                    expected_result=pos.get("expected_result"),
                ))
    return lines


def all_lines() -> List[LessonLine]:
    return trap_lines() + theory_tree_lines()


# --------------------------------------------------------------------------
# Legality (no engine)
# --------------------------------------------------------------------------

def legality_failures(line: LessonLine) -> List[Dict[str, Any]]:
    board = chess.Board(line.start_fen)
    if not board.is_valid():
        # e.g. the side NOT to move is in check.  Engines crash on these.
        return [{
            "lesson": f"{line.source}:{line.key}",
            "index": -1,
            "move": None,
            "fen_before": line.start_fen,
            "problem": "illegal_start_position",
            "detail": str(board.status()),
        }]
    for index, san in enumerate(line.moves):
        try:
            board.push_san(san)
        except ValueError as exc:
            return [{
                "lesson": f"{line.source}:{line.key}",
                "index": index,
                "move": san,
                "fen_before": board.fen(),
                "problem": "illegal",
                "detail": str(exc),
            }]
    return []


# --------------------------------------------------------------------------
# Engine grading
# --------------------------------------------------------------------------

def _cp(score: chess.engine.PovScore, color: chess.Color) -> int:
    return score.pov(color).score(mate_score=MATE_SCORE)


def _result(cp: int) -> str:
    if cp >= WIN_CP:
        return "win"
    if cp <= -WIN_CP:
        return "loss"
    if abs(cp) <= DRAW_CP:
        return "draw"
    return "unclear"


_RANK = {"loss": 0, "draw": 1, "win": 2}


def _describe(score: chess.engine.PovScore, color: chess.Color) -> str:
    rel = score.pov(color)
    mate = rel.mate()
    if mate is not None:
        return f"mate in {mate}" if mate > 0 else f"mated in {-mate}"
    return f"{rel.score():+d} cp"


def grade_line(line: LessonLine, engine: chess.engine.SimpleEngine,
               limit: chess.engine.Limit) -> Dict[str, Any]:
    """Grade every move from graded_from on.  Returns failures + notes."""
    failures: List[Dict[str, Any]] = []
    notes: List[Dict[str, Any]] = []
    board = chess.Board(line.start_fen)
    student = chess.WHITE if line.student_color == "white" else chess.BLACK
    illegal = legality_failures(line)
    if illegal:
        return {"failures": illegal, "notes": []}

    for index, san in enumerate(line.moves):
        move = board.parse_san(san)
        if index < line.graded_from:
            board.push(move)
            continue
        mover = board.turn
        fen = board.fen()
        best_info = engine.analyse(board, limit)
        best_move = best_info["pv"][0]
        best_score = best_info["score"]
        if move == best_move:
            played_score = best_score
        else:
            played_score = engine.analyse(board, limit, root_moves=[move])["score"]
        best_cp = _cp(best_score, mover)
        played_cp = _cp(played_score, mover)
        loss = max(0, best_cp - played_cp)
        row = {
            "lesson": f"{line.source}:{line.key}",
            "index": index,
            "move_number": board.fullmove_number,
            "side": "white" if mover == chess.WHITE else "black",
            "role": "student" if mover == student else "opponent",
            "phase": "setup" if index < line.line_from else "line",
            "move": san,
            "fen_before": fen,
            "engine_best": board.san(best_move),
            "best": _describe(best_score, mover),
            "played": _describe(played_score, mover),
            "loss_cp": loss,
        }
        if line.endgame:
            before, after = _result(best_cp), _result(played_cp)
            row["result_best"], row["result_played"] = before, after
            if line.expected_result and index == 0 and mover == student:
                if before != line.expected_result:
                    failures.append({**row, "problem": "expected_result_wrong",
                                     "detail": f"lesson says {line.expected_result}, engine says {before}"})
            ok = loss <= MAX_STUDENT_LOSS_CP or (
                before == after and before in _RANK)
            if "unclear" in (before, after) and loss > MAX_STUDENT_LOSS_CP:
                ok = False
        else:
            ok = loss <= (MAX_STUDENT_LOSS_CP if mover == student else MAX_REPLY_LOSS_CP)

        if mover == student:
            if not ok:
                failures.append({**row, "problem": "student_move_loses"})
        elif not ok:
            text = line.explanations.get(index)
            if text:
                notes.append({**row, "problem": "explained_deviation", "explanation": text})
            else:
                failures.append({**row, "problem": "unexplained_reply"})
        elif line.endgame and move != best_move:
            b, p = best_score.pov(mover).mate(), played_score.pov(mover).mate()
            if b is not None and p is not None and p > b:
                notes.append({**row, "problem": "shorter_defence",
                              "detail": f"mated {(-p) if p < 0 else p} vs best {(-b) if b < 0 else b}"})
        board.push(move)

    return {"failures": failures, "notes": notes}


def open_engine(command: List[str], threads: int = 4, hash_mb: int = 256) -> chess.engine.SimpleEngine:
    engine = chess.engine.SimpleEngine.popen_uci(command)
    engine.configure({"Threads": threads, "Hash": hash_mb})
    return engine


def evidence_record(line: LessonLine, graded: Dict[str, Any], depth: int, engine_name: str) -> Dict[str, Any]:
    return {
        "line_hash": line.line_hash(),
        "passed": not graded["failures"],
        "failures": len(graded["failures"]),
        "depth": depth,
        "engine": engine_name,
    }
