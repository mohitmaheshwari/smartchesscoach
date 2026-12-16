"""Check every authored lesson line against the board and the engine.

Two sources of authored lines (the two the app serves):

  data/traps.json                       trap lines, served two ways by
                                        trick_library_service: "execution" (the
                                        student plays the trap side from move 1)
                                        and "avoidance" (the student plays the
                                        victim after the defense setup)
  data/coaching/endgame_theory_tree.json   the endgame lessons Play with Coach
                                        serves: one authored move per position

Rules (Milestone 1, Step 3b, thresholds set by the coordinator 16 Dec):

  HARD FAIL (the test fails):
  * an illegal start position (board.is_valid()) or an illegal move;
  * a student move that loses 150 cp or more, or allows mate, or in an
    endgame gives away the result (win to draw, draw to loss);
  * an opponent move off the engine's choice (more than 50 cp) that the
    lesson neither explains nor uses as bait, unless it is a setup move up to
    move 12 within 100 cp of the engine's best (real opening theory).
  REVIEW (written to data/lesson_lines_review.json, printed by the test):
  * a student move losing more than 50 and less than 150 cp;
  * bait: in an execution line, a victim move before the trap line that the
    trap line then wins with (line ends at +300 cp, or mate, for the student);
  * an explained opponent deviation, so a person reads the text against the board;
  * an opening reply: an opponent setup move up to move 12, 51-100 cp off.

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
REVIEW_PATH = BACKEND_DIR / "data" / "lesson_lines_review.json"

START_FEN = chess.STARTING_FEN
MAX_STUDENT_LOSS_CP = 50
MAX_REPLY_LOSS_CP = 50
HARD_LOSS_CP = 150   # a student move losing this much (or allowing mate) fails
# An opening plan or trap setup shows the moves real opponents play, not only
# the engine's first choice (coordinator, 16 Dec: 2...Nf6 against the Marshall
# is normal theory).  An OPPONENT setup move up to move 12 is fine within this.
OPENING_REPLY_MAX_CP = 100
OPENING_PHASE_LAST_MOVE = 12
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
    """Grade every move from graded_from on.

    Returns {"failures": hard failures, "review": items a person reads, "line_end": ...}.
    Hard: an illegal start or move; a student move that loses HARD_LOSS_CP or
    more, allows mate, or (endgame) gives away the result; an opponent move
    that is neither engine-endorsed, nor explained, nor bait.
    Review: a student move losing 50..149 cp; bait; an explained deviation.
    """
    failures: List[Dict[str, Any]] = []
    review: List[Dict[str, Any]] = []
    board = chess.Board(line.start_fen)
    student = chess.WHITE if line.student_color == "white" else chess.BLACK
    illegal = legality_failures(line)
    if illegal:
        return {"failures": illegal, "review": [], "line_end": None}

    deviations: List[Dict[str, Any]] = []   # opponent moves outside the engine's choice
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
        played_mate = played_score.pov(mover).mate()
        best_mate = best_score.pov(mover).mate()
        allows_mate = played_mate is not None and played_mate < 0 and not (
            best_mate is not None and best_mate < 0)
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
            if line.expected_result and index == 0 and mover == student \
                    and before != line.expected_result:
                failures.append({**row, "problem": "expected_result_wrong",
                                 "detail": f"lesson says {line.expected_result}, engine says {before}"})
            if before in _RANK and after in _RANK:
                hard = _RANK[after] < _RANK[before]
                soft = False
            else:
                hard = loss >= HARD_LOSS_CP
                soft = MAX_STUDENT_LOSS_CP < loss < HARD_LOSS_CP
            off_engine = hard or soft
        else:
            hard = loss >= HARD_LOSS_CP or allows_mate
            soft = MAX_STUDENT_LOSS_CP < loss < HARD_LOSS_CP
            off_engine = loss > MAX_REPLY_LOSS_CP

        if mover == student:
            if hard:
                failures.append({**row, "problem": "mate_allowed" if allows_mate else "student_move_loses"})
            elif soft:
                review.append({**row, "problem": "student_move_inexact"})
        elif off_engine:
            text = line.explanations.get(index)
            if text:
                review.append({**row, "problem": "explained_deviation", "explanation": text})
            else:
                deviations.append(row)
        board.push(move)

    line_end = _line_end(board, student, engine, limit)
    for row in deviations:
        # Bait: the trap side's opponent errs before the trap line, and the
        # line then wins with it.  Only execution-style lines have bait.
        if row["phase"] == "setup" and line.graded_from == 0 and line_end["cp"] >= WIN_CP:
            review.append({**row, "problem": "bait", "line_end": line_end["text"]})
        elif (row["phase"] == "setup" and row["move_number"] <= OPENING_PHASE_LAST_MOVE
              and row["loss_cp"] <= OPENING_REPLY_MAX_CP):
            review.append({**row, "problem": "opening_reply",
                           "detail": f"opponent setup move within {OPENING_REPLY_MAX_CP} cp "
                                     f"by move {OPENING_PHASE_LAST_MOVE}"})
        else:
            failures.append({**row, "problem": "unexplained_reply", "line_end": line_end["text"]})
    return {"failures": failures, "review": review, "line_end": line_end}


def _line_end(board: chess.Board, student: chess.Color,
              engine: chess.engine.SimpleEngine, limit: chess.engine.Limit) -> Dict[str, Any]:
    if board.is_checkmate():
        won = board.turn != student
        return {"cp": MATE_SCORE if won else -MATE_SCORE,
                "text": "student mates" if won else "student is mated"}
    if board.is_game_over():
        return {"cp": 0, "text": "game over: " + board.result()}
    score = engine.analyse(board, limit)["score"]
    return {"cp": _cp(score, student), "text": _describe(score, student) + " for the student"}


def open_engine(command: List[str], threads: int = 4, hash_mb: int = 256) -> chess.engine.SimpleEngine:
    engine = chess.engine.SimpleEngine.popen_uci(command)
    engine.configure({"Threads": threads, "Hash": hash_mb})
    return engine


def evidence_record(line: LessonLine, graded: Dict[str, Any], depth: int, engine_name: str) -> Dict[str, Any]:
    return {
        "line_hash": line.line_hash(),
        "passed": not graded["failures"],
        "failures": len(graded["failures"]),
        "review": len(graded["review"]),
        "depth": depth,
        "engine": engine_name,
    }
