"""Check every authored lesson line against the board and the engine.

Three sources of authored lines (the ones the app serves):

  data/traps.json                       trap lines, served two ways by
                                        trick_library_service: "execution" (the
                                        student plays the trap side from move 1)
                                        and "avoidance" (the student plays the
                                        victim after the defense setup)
  data/coaching/endgame_theory_tree.json   the endgame lessons Play with Coach
                                        serves: one authored move per position
  data/opening_curriculum.json          opening lessons: each variation (main
                                        line + its moves), each path of the move
                                        tree, each opening trap, each critical
                                        position's best moves.  Variations under
                                        "quarantined_variations" are not served
                                        (nothing reads that key) and not graded.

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
  * an opening reply: an opponent setup move up to move 12, 51-100 cp off;
  * a student gamble: an opening trap the data marks trap_type "bait" (the
    student's trigger move is a deliberate gamble the lesson names, e.g.
    Legal's Mate).  Listed with its loss, never a pass on its own;
  * a decided review: a line in DECIDED_REVIEW, kept by a named person's
    decision although one opponent move is just over a limit;
  * a gambit or trick (traps only, Mohit 16 Dec 2026): a student move losing
    150 cp or more whose line still ends clearly won for the student (+300 or
    mate), i.e. the punishment works when the opponent falls for it.  The
    lesson text must not claim the trick wins against a good reply; a person
    reads it.  A line that does not end won still fails.
  * a cautionary gambit (traps only, coordinator 16 Dec 2026 under the same
    rule): the other half of it.  The lesson teaches a gambit that does NOT
    work and shows the defender refuting it, so the payoff never appears on
    purpose.  Needs an authored "cautionary": true plus three engine facts;
    see _cautionary_holds.  Still only a review item.

Repeatable: one engine thread and a cleared hash for every position, so the
same line gets the same score on every run (multi-thread search moved lines
near the 100 cp limit across the limit between runs, 16 Dec 2026).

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
OPENINGS_PATH = BACKEND_DIR / "data" / "opening_curriculum.json"
EVIDENCE_PATH = BACKEND_DIR / "data" / "lesson_line_evidence.json"
REVIEW_PATH = BACKEND_DIR / "data" / "lesson_lines_review.json"

START_FEN = chess.STARTING_FEN

# THE GRADED DEPTH.  Every bar below is calibrated to it, so every lesson is
# graded here and verdicts stay comparable between lessons.
#
# This is a decision, not a default (coordinator, 17 Dec 2026).  Measured that
# day on Stockfish 17.1: deeper search lowers the measured loss systematically,
# and never raised it.  Every near-bar decision in the corpus fell between
# depth 18 and depth 22 -- czech_benoni 9.f4 116 -> 99, nimzo_nf3 6.Bc4
# 133 -> 91, qi_fianchetto 10.Bf4 114 -> 102, the Grunfeld break 184 -> 150 at
# depth 20 -> 146.  So re-grading at any other depth re-opens an arbitrary set
# of past decisions, in the lenient direction only, and a lesson cleared at a
# depth no other line was graded at cannot be compared with any of them.
#
# Do not re-grade one lesson deeper to settle an argument about it.  To change
# the depth, re-baseline the whole corpus and say so in the evidence file.
GRADED_DEPTH = 18

MAX_STUDENT_LOSS_CP = 50
MAX_REPLY_LOSS_CP = 50
HARD_LOSS_CP = 150   # a student move losing this much (or allowing mate) fails
# An opening plan or trap setup shows the moves real opponents play, not only
# the engine's first choice (coordinator, 16 Dec: 2...Nf6 against the Marshall
# is normal theory).  An OPPONENT setup move up to move 12 is fine within this.
OPENING_REPLY_MAX_CP = 100
OPENING_PHASE_LAST_MOVE = 12
MATE_SCORE = 100_000

GAMBIT_NOTE = "gambit/trick: engine score not a gate (Mohit 16 Dec)"

# Lines a named person decided to keep although one opponent move is just over
# a hard limit.  Each is still listed for review ("decided_review"), with the
# decision; never a student move, and never more than HARD_LOSS_CP off.
DECIDED_REVIEW = {
    "openings:scandinavian_defense/variation/scand_nf6": (
        "Coordinator, 16 Dec 2026: the opponent's 9.O-O is just over 100 cp; "
        "keep the line served and list it for review."),
}
WIN_CP = 300     # at or above: the engine calls it won
DRAW_CP = 100    # at or below in size: the engine calls it level

# A defender is "clearly better" at this much or more.  Deliberately REUSES the
# 100 cp already agreed for an opening reply (OPENING_REPLY_MAX_CP) rather than
# introducing a new number, so the cautionary mode below adds no new threshold
# (coordinator, 16 Dec 2026).
DEFENDER_CLEAR_CP = OPENING_REPLY_MAX_CP

CAUTIONARY_NOTE = (
    "cautionary gambit: the lesson teaches the gambit and shows the honest "
    "refutation (Mohit 16 Dec, the engine checks that the refutation is real)"
)


@dataclass
class LessonLine:
    source: str                 # traps | theory_tree | openings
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
    gamble_index: Optional[int] = None      # openings: a bait trap's student trigger move
    cautionary: bool = False                # traps: authored "cautionary": true
    cautionary_decision: Optional[str] = None   # who decided, from the data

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
                # Only the execution line teaches the gambit, so only it can be
                # cautionary; an avoidance line is played by the victim.
                cautionary=bool(trap.get("cautionary")),
                cautionary_decision=(str(trap.get("cautionary_decided_by"))
                                     if trap.get("cautionary_decided_by") else None),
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


def _full_fen(pattern: str) -> Optional[str]:
    parts = str(pattern or "").split()
    if len(parts) < 4:
        return None
    if len(parts) < 6:
        parts = parts + ["0", "1"][len(parts) - 4:]
    try:
        chess.Board(" ".join(parts))
    except ValueError:
        return None
    return " ".join(parts)


def _tree_paths(node: Any, color: str, path: List[str], notes: Dict[int, str]):
    """Every root-to-leaf path of an opening move tree, with its opponent notes.

    Tree shape: {move: {next?, idea_opponent?, responses?}}.  A White opening's
    root keys are the student's first moves, and their "next" repeats the
    child's, so it is skipped.  A Black opening's root keys are White's first
    moves and "next" is the student's reply.  "idea_opponent" on a node
    explains the move that leads to it.
    """
    for move, child in (node or {}).items():
        here = path + [str(move)]
        here_notes = dict(notes)
        if isinstance(child, dict) and child.get("idea_opponent"):
            here_notes[len(path)] = str(child["idea_opponent"])
        skip_next = not path and color == "white"
        if isinstance(child, dict) and child.get("next") and not skip_next:
            here = here + [str(child["next"])]
        sub = child.get("responses") if isinstance(child, dict) else None
        if sub:
            yield from _tree_paths(sub, color, here, here_notes)
        else:
            yield here, here_notes


def opening_lines(path: Path = OPENINGS_PATH) -> List[LessonLine]:
    lines = []
    for key, opening in _load(path).items():
        if str(key).startswith("_") or not isinstance(opening, dict):
            continue
        color = str(opening.get("color") or "white")
        main = [str(m) for m in opening.get("main_line") or []]
        for var_key, var in (opening.get("variations") or {}).items():
            moves = main + [str(m) for m in var.get("moves_from_parent") or []] \
                + [str(m) for m in var.get("continuation") or []]
            if moves:
                lines.append(LessonLine("openings", f"{key}/variation/{var_key}", START_FEN,
                                        moves, color, 0, line_from=len(moves)))
        for i, (moves, notes) in enumerate(_tree_paths(opening.get("tree") or {}, color, [], {})):
            lines.append(LessonLine("openings", f"{key}/tree/{i}", START_FEN, moves, color, 0,
                                    explanations=notes, line_from=len(moves)))
        for trap in opening.get("traps") or []:
            after = [str(m) for m in trap.get("trigger_after") or []]
            trigger = trap.get("trigger_move")
            name = f"{key}/trap/{trap.get('name')}"
            if trap.get("trap_type") == "bait" and trigger:
                # The trigger is the student's own bait; the opponent's
                # acceptance is not named in the entry, so the line stops here.
                moves = after + [str(trigger)]
                lines.append(LessonLine("openings", name, START_FEN, moves, color, len(moves) - 1,
                                        line_from=len(moves), gamble_index=len(moves) - 1))
            elif trigger and trap.get("our_reply"):
                moves = after + [str(trigger), str(trap["our_reply"])]
                lines.append(LessonLine("openings", name, START_FEN, moves, color, len(moves) - 1,
                                        line_from=len(moves)))
        for crit_key, crit in (opening.get("critical_positions") or {}).items():
            fen = _full_fen(crit.get("fen_pattern"))
            if not fen:
                continue
            side = "white" if chess.Board(fen).turn == chess.WHITE else "black"
            for move in crit.get("best_moves") or {}:
                lines.append(LessonLine("openings", f"{key}/critical/{crit_key}/{move}", fen,
                                        [str(move)], side, 0))
    return lines


def all_lines() -> List[LessonLine]:
    return trap_lines() + theory_tree_lines() + opening_lines()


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
    student_losses: List[Dict[str, Any]] = []   # student moves losing HARD_LOSS_CP or more
    # The position after each graded move, scored from the DEFENDER's side (the
    # one the student is playing against).  Only the cautionary mode reads it.
    defender_cp: List[tuple] = []
    for index, san in enumerate(line.moves):
        move = board.parse_san(san)
        if index < line.graded_from:
            board.push(move)
            continue
        mover = board.turn
        fen = board.fen()
        game = f"{line.source}:{line.key}#{index}"   # new id = ucinewgame = cleared hash
        best_info = engine.analyse(board, limit, game=game)
        best_move = best_info["pv"][0]
        best_score = best_info["score"]
        if move == best_move:
            played_score = best_score
        else:
            played_score = engine.analyse(board, limit, root_moves=[move], game=game)["score"]
        best_cp = _cp(best_score, mover)
        played_cp = _cp(played_score, mover)
        loss = max(0, best_cp - played_cp)
        defender_cp.append((index, _cp(played_score, not student)))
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
            if hard and index == line.gamble_index:
                review.append({**row, "problem": "student_gamble"})
            elif hard and allows_mate:
                failures.append({**row, "problem": "mate_allowed"})
            elif hard:
                student_losses.append(row)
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
    cautionary_ok = _cautionary_holds(line, line_end, defender_cp, student_losses)
    for row in student_losses:
        # Mohit, 16 Dec 2026: "gambits should come back, anything that coach
        # teaches as tricks, we don't follow engine as humans don't understand
        # maths that well."  A trap's own gambit or trick move is not gated by
        # its engine score, as long as the punishment works when the opponent
        # falls for it: the line ends clearly won for the student.
        if line.source == "traps" and line_end["cp"] >= WIN_CP:
            review.append({**row, "problem": "gambit_trick", "line_end": line_end["text"],
                           "detail": GAMBIT_NOTE})
        elif cautionary_ok:
            # The other half of the same rule: a lesson that teaches the gambit
            # and then shows the refutation honestly.  The payoff never appears
            # on purpose, so the +300 bar above cannot speak for it.
            review.append({**row, "problem": "cautionary", "line_end": line_end["text"],
                           "detail": CAUTIONARY_NOTE,
                           "decision": line.cautionary_decision})
        else:
            failures.append({**row, "problem": "student_move_loses", "line_end": line_end["text"]})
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
        elif (f"{line.source}:{line.key}" in DECIDED_REVIEW
              and row["loss_cp"] < HARD_LOSS_CP):
            review.append({**row, "problem": "decided_review",
                           "decision": DECIDED_REVIEW[f"{line.source}:{line.key}"]})
        else:
            failures.append({**row, "problem": "unexplained_reply", "line_end": line_end["text"]})
    return {"failures": failures, "review": review, "line_end": line_end}


def _is_mate_score(cp: int) -> bool:
    """A score _cp() produced from a forced mate (mate_score=MATE_SCORE)."""
    return abs(cp) >= MATE_SCORE - 1_000


def _cautionary_holds(line: LessonLine, line_end: Dict[str, Any],
                      defender_cp: List[tuple], student_losses: List[Dict[str, Any]]) -> bool:
    """Is this a gambit taught honestly, refutation and all?

    Mohit, 16 Dec 2026: gambits and tricks come back, and the engine checks the
    facts - either the punishment works, or the refutation is shown honestly.
    The gambit_trick branch covers the first half (the line ends won).  This
    covers the second: the lesson says the gambit does not work and the line
    shows the defender refuting it.  Decided by the coordinator, 16 Dec 2026,
    after an earlier "every defender move within a slack" test was measured and
    rejected: the one off-best defender move in the Halloween line (101 cp on
    Stockfish 17.1, 122 on 19) is the very branch the lesson is about, and no
    slack in this file admits it without being chosen to fit that one lesson.

    All four must hold, and the line is still only a REVIEW item, never a
    silent pass:

    1. the data says so - an authored "cautionary": true, with the decision
       recorded in the file.  Never read from the lesson's prose: the engine is
       the judge and prose is never read for chess truth (see the module note).
    2. the line ENDS with the defender clearly better - DEFENDER_CLEAR_CP, the
       100 cp reused from OPENING_REPLY_MAX_CP, no new number.
    3. the defender never drops below 0 from the gambit move on, so the
       refutation is never handed back in the middle of the line.  Measured
       from the gambit, not from move 1: before the sacrifice there is no
       refutation to give back, and every line starts with White a little
       better, which would fail every lesson ever written.
    4. no forced mate anywhere in the line, for either side.
    """
    if not (line.cautionary and student_losses):
        return False
    if -line_end["cp"] < DEFENDER_CLEAR_CP:          # 2
        return False
    gambit_at = min(row["index"] for row in student_losses)
    after_gambit = [cp for index, cp in defender_cp if index >= gambit_at]
    if not after_gambit or min(after_gambit) < 0:    # 3
        return False
    if _is_mate_score(line_end["cp"]) or any(          # 4
            _is_mate_score(cp) for _, cp in defender_cp):
        return False
    return True


def _line_end(board: chess.Board, student: chess.Color,
              engine: chess.engine.SimpleEngine, limit: chess.engine.Limit) -> Dict[str, Any]:
    if board.is_checkmate():
        won = board.turn != student
        return {"cp": MATE_SCORE if won else -MATE_SCORE,
                "text": "student mates" if won else "student is mated"}
    if board.is_game_over():
        return {"cp": 0, "text": "game over: " + board.result()}
    score = engine.analyse(board, limit, game=object())["score"]
    return {"cp": _cp(score, student), "text": _describe(score, student) + " for the student"}


def open_engine(command: List[str], threads: int = 1, hash_mb: int = 256) -> chess.engine.SimpleEngine:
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
