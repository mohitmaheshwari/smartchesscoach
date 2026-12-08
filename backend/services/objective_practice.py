"""The map from a coaching objective to a situation the student can play.

docs/objective_practice_connection_scope.md. Directive section 6.

Before this module the two halves existed and never met. The objective side is
real: `user_active_focus` holds one active weakness focus for 60 users
(measured in prod 2026-12-08), carrying the evidence it was picked on and the
one-line instruction the student was given. The situation side is real too:
`move_observations` holds 822,945 rows, each one a decision the student
actually made, with the position in front of them at the time. And Play With
Coach has taken a `starting_fen` since it was written.

Nothing joined them. 0 of 516 coach sessions ever started from a position
other than the opening, so the "Today's goal" card was a sentence next to a
board that knew nothing about it.

What this module does NOT do, per the directive's boundaries: it adds no
detector, no prover and no lesson type, it does not touch the teaching engine,
and it never writes to the focus. It reads rows that already exist and names
one of them.

Two objectives, not one, because a map with a single entry is not a map. They
are the two stored topic_keys with a board source a detector can prove:

    piece_safety    36 of 60 users   36/36 have >=5 positions (median 43, min 7)
    missed_tactic    7 of 60 users    7/7 have >=1, 6/7 have >=5 (median 12)

The other two stored objectives get nothing, and that is reported rather than
papered over:

    king_safety     6 users   0 of 6 have a position any detector proves
    time_management 11 users  not a board objective at all

So 43 of 60 users (72%) can be handed practice today and 17 cannot.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Mapping, Optional

logger = logging.getLogger(__name__)

SCHEMA_VERSION = "objective_practice.v1"

# How many recent qualifying positions to pull before filtering out the ones
# already served. The store it filters against holds 118 rows in total, so a
# student cannot have exhausted a window this size.
CANDIDATE_LIMIT = 40

# Assistance levels recorded with an attempt (directive section 9 asks for
# "assistance provided"). Kept to two: either the student was shown the extra
# line or they were not.
ASSIST_NONE = "none"
ASSIST_HINT = "hint_shown"


# ---------------------------------------------------------------------------
# objective definitions
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class PracticeObjective:
    """One objective, and how to turn it into a position and a verdict."""

    topic_key: str
    # The question the student is asked to hold in their head. Two sentences
    # at most, plain English, no numbers.
    question: str
    # The mongo predicate that finds a decision this objective is about. It is
    # the detector's own verdict, never a cp_loss ranking: ranking by raw
    # cp_loss picks positions that were already lost.
    selector: Mapping[str, Any]
    # Reads the chosen observation row and returns the one or more moves that
    # satisfy the objective, or None when the row does not name any.
    target_moves: Callable[[Mapping[str, Any]], Optional[List[str]]]
    # Builds the "why this position" line from the row. Plain English.
    recall: Callable[[Mapping[str, Any]], str]


def _ds_targets(row: Mapping[str, Any]) -> Optional[List[str]]:
    """piece_safety is graded by the prover, not by a stored move list.

    `destination_safety_exact` proves that the square the student moved TO
    could be taken. It does not name a safe alternative, and inventing one
    would be a claim nothing here can support. The grader runs the same
    prover on whatever the student plays instead.
    """
    return None


def _ds_recall(row: Mapping[str, Any]) -> str:
    fact = row.get("destination_safety_exact") or {}
    played = row.get("move_san") or "that move"
    square = fact.get("destination")
    reply = fact.get("opponent_reply_san")
    piece = fact.get("moved_piece")
    if square and reply and piece:
        return (f"You played {played}, putting your {piece} on {square}, "
                f"and {reply} took it.")
    if reply:
        return f"You played {played} and {reply} took the piece."
    return f"You played {played} and lost the piece you had just moved."


def _tactic_targets(row: Mapping[str, Any]) -> Optional[List[str]]:
    """The moves the opportunity detector can actually prove win something.

    Only the `coachable` branches are read. On the raw `fires` flag a sampled
    row called Bxe2 a missed chance when the player had taken the same queen
    with a different piece, and the detector itself said coachable: false.
    `fires` is 20,410 rows in the corpus; `coachable` is 4,891.
    """
    opp = row.get("tactic_opportunity") or {}
    moves: List[str] = []
    for branch in ("mate_in_one", "free_material"):
        part = opp.get(branch) or {}
        if part.get("coachable") is True:
            for uci in part.get("chances") or []:
                if isinstance(uci, str) and uci and uci not in moves:
                    moves.append(uci)
    return moves or None


def _tactic_recall(row: Mapping[str, Any]) -> str:
    """Said so it stays true when the played move ALSO won something.

    The first wording was "There was something to win and you played Qxf3
    instead", which implies the move won nothing. Checked by hand on the
    position this code picked for the owner's own account on 2026-12-08,
    Qxf3 takes White's queen. The detector proves a different move wins
    material; it does not prove the played move did not. Saying it did would
    be a false claim in warm prose, which is the worst kind.
    """
    played = row.get("move_san") or "your move"
    return (f"Here you played {played}. There is a move in this position "
            f"that wins material, and I would like you to find it.")


OBJECTIVES: Dict[str, PracticeObjective] = {
    "piece_safety": PracticeObjective(
        topic_key="piece_safety",
        question=("Before you commit, ask whether they can take the piece you "
                  "just moved. Find a move that leaves nothing of yours hanging."),
        selector={"destination_safety_exact.fires": True},
        target_moves=_ds_targets,
        recall=_ds_recall,
    ),
    "missed_tactic": PracticeObjective(
        topic_key="missed_tactic",
        question=("Look for what you can win here before anything else. There "
                  "is something in this position."),
        selector={"$or": [
            {"tactic_opportunity.free_material.coachable": True},
            {"tactic_opportunity.mate_in_one.coachable": True},
        ]},
        target_moves=_tactic_targets,
        recall=_tactic_recall,
    ),
}

# Objectives that are stored and real but have nothing to practise on a board.
# The reason travels with the refusal so a surface can say the true thing
# instead of inventing a position.
NO_BOARD_SOURCE = {
    "king_safety": ("no_detector_source",
                    "Measured 2026-12-08: 0 of the 6 users with this focus have "
                    "a position any shipped detector proves."),
    "time_management": ("not_a_board_objective",
                        "How long a move took is not a decision a position can "
                        "put back in front of the student."),
}


def practice_objective_for(topic_key: Optional[str]) -> Optional[PracticeObjective]:
    return OBJECTIVES.get(str(topic_key or ""))


# ---------------------------------------------------------------------------
# selecting a situation
# ---------------------------------------------------------------------------
def position_reference(game_id: Any, move_number: Any) -> str:
    """The resolvable reference `training_solve_attempts.position_id` uses.

    Existing rows are already in this form (`game_7bdc02d0c35b_m29`), so an
    attempt written here joins back to a game and a move without a migration.

    Production holds two game_id spellings: measured 2026-12-08, 661 of
    27,665 games (2.4%) already carry a `game_` prefix and the rest are bare
    UUIDs. The prefix is stripped before it is added, or the same move would
    get two different references and be served twice.
    """
    ident = str(game_id or "")
    if ident.startswith("game_"):
        ident = ident[len("game_"):]
    return f"game_{ident}_m{move_number}"


def _side_to_move(fen: Optional[str]) -> Optional[str]:
    """Whose move it is in the stored position, read off the FEN itself.

    The student's own colour is on the row too, but the practice board has to
    be set from the position, and a row whose colour and FEN disagree would
    open the board for the wrong player.
    """
    parts = str(fen or "").split(" ")
    if len(parts) < 2:
        return None
    return {"w": "white", "b": "black"}.get(parts[1])


async def _already_served(db, user_id: str) -> set:
    refs = set()
    try:
        cursor = db.training_solve_attempts.find(
            {"user_id": user_id}, {"_id": 0, "position_id": 1})
        async for row in cursor:
            ref = row.get("position_id")
            if ref:
                refs.add(ref)
    except Exception as exc:  # pragma: no cover - store unavailable
        logger.warning("objective_practice: could not read served positions (%s)",
                       str(exc)[:120])
    return refs


def _refusal(reason: str, detail: str, topic_key: Optional[str] = None) -> Dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "has_practice": False,
        "topic_key": topic_key,
        "reason": reason,
        "detail": detail,
    }


async def select_practice_situation(db, user_id: str,
                                    focus: Optional[Mapping[str, Any]] = None
                                    ) -> Dict[str, Any]:
    """One position from this student's own games for their current objective.

    Returns either a situation or a refusal naming why there is none. It never
    returns a position for an objective it cannot grade, and never invents one
    when the student has no qualifying decision on record.

    `focus` may be passed in by a caller that has already read the bundle; it
    is read through services.focus_bridge otherwise, which is the one
    canonical reader for "what is this player working on".
    """
    if focus is None:
        try:
            from services.focus_bridge import get_active_focus_bundle
            focus = await get_active_focus_bundle(db, user_id)
        except Exception as exc:
            logger.warning("objective_practice: focus read failed (%s)", str(exc)[:120])
            return _refusal("focus_unavailable",
                            "Could not read what this student is working on.")

    topic_key = (focus or {}).get("topic_key")
    if not topic_key:
        return _refusal("no_objective",
                        "This student has no active objective to practise.")

    if topic_key in NO_BOARD_SOURCE:
        reason, detail = NO_BOARD_SOURCE[topic_key]
        return _refusal(reason, detail, topic_key)

    objective = practice_objective_for(topic_key)
    if objective is None:
        return _refusal("objective_not_mapped",
                        f"No practice situation is defined for {topic_key}.",
                        topic_key)

    query = {
        "user_id": user_id,
        "fen_before": {"$type": "string"},
        **objective.selector,
    }
    projection = {
        "_id": 0, "fen_before": 1, "move_san": 1, "move_uci": 1, "game_id": 1,
        "move_number": 1, "ply": 1, "color": 1, "phase": 1, "cp_loss": 1,
        "destination_safety_exact": 1, "tactic_opportunity": 1,
    }
    try:
        rows = await db.move_observations.find(query, projection).sort(
            "derived_at", -1).to_list(length=CANDIDATE_LIMIT)
    except Exception as exc:
        logger.warning("objective_practice: observation read failed (%s)", str(exc)[:120])
        return _refusal("observations_unavailable",
                        "Could not read this student's own decisions.", topic_key)

    if not rows:
        return _refusal("no_qualifying_position",
                        "This student has no recorded decision this objective "
                        "is about.", topic_key)

    served = await _already_served(db, user_id)
    skipped_served = 0
    skipped_unprovable = 0
    for row in rows:
        ref = position_reference(row.get("game_id"), row.get("move_number"))
        if ref in served:
            skipped_served += 1
            continue
        targets = objective.target_moves(row)
        if objective.topic_key == "missed_tactic" and not targets:
            # The row qualified on one branch but carries no provable move;
            # nothing to ask the student for.
            skipped_unprovable += 1
            continue
        return {
            "schema_version": SCHEMA_VERSION,
            "has_practice": True,
            "topic_key": objective.topic_key,
            "position_id": ref,
            "fen": row.get("fen_before"),
            "to_move": _side_to_move(row.get("fen_before")),
            "student_color": row.get("color"),
            "question": objective.question,
            "recall": objective.recall(row),
            "played_before": row.get("move_san"),
            "played_before_uci": row.get("move_uci"),
            "target_moves": targets,
            "source": {
                "game_id": row.get("game_id"),
                "move_number": row.get("move_number"),
                "ply": row.get("ply"),
                "phase": row.get("phase"),
            },
            "instruction_text": (focus or {}).get("instruction_text"),
        }

    # Two different reasons the loop can fall through, and they are not the
    # same thing to say. "Already practised" is progress; "nothing provable"
    # is a gap in the evidence, and reporting the first when the second is
    # true would hide it.
    if skipped_served and not skipped_unprovable:
        return _refusal("all_positions_served",
                        "Every position this objective is about has already "
                        "been practised.", topic_key)
    if skipped_unprovable and not skipped_served:
        return _refusal("no_provable_target",
                        "The decisions on record for this objective name no "
                        "move that can be proved, so there is nothing to ask "
                        "for.", topic_key)
    return _refusal("no_unserved_provable_position",
                    f"Of {len(rows)} recorded decisions, {skipped_served} were "
                    f"already practised and {skipped_unprovable} name no "
                    f"provable move.", topic_key)


# ---------------------------------------------------------------------------
# grading one attempt
# ---------------------------------------------------------------------------
def grade_attempt(situation: Mapping[str, Any], move: str) -> Dict[str, Any]:
    """Judge the student's move against the objective, and say it in two lines.

    The verdict is "met", "not_met" or "unmeasured". "unmeasured" is a real
    answer: for piece safety the prover declines a pawn or king move, because
    the concept is about a knight, bishop, rook or queen walking onto a square
    that can take it. Saying nothing is better than grading on something else.
    """
    topic_key = situation.get("topic_key")
    fen = situation.get("fen")
    played = str(move or "").strip()

    if topic_key == "piece_safety":
        from services.destination_safety_detector import (
            grade_destination_safety_candidate)
        graded = grade_destination_safety_candidate(fen, played)
        status = graded.get("status")
        square = graded.get("destination")
        piece = graded.get("moved_piece")
        if status == "pass":
            return {
                "verdict": "met",
                "coaching": (f"Your {piece} is safe on {square}. Nothing of "
                             f"yours can be taken there."),
                "evidence": graded,
            }
        if status == "fail":
            loss = graded.get("net_material_loss_cp")
            return {
                "verdict": "not_met",
                "coaching": (f"They can take your {piece} on {square}, and you "
                             f"do not get it back. Check what guards a square "
                             f"before you put a piece on it."),
                "evidence": graded,
                "net_material_loss_cp": loss,
            }
        return {
            "verdict": "unmeasured",
            "coaching": ("That is not the kind of move this check is about. "
                         "It looks at a knight, bishop, rook or queen moving "
                         "onto a square the opponent can take it on."),
            "evidence": graded,
        }

    if topic_key == "missed_tactic":
        targets = [str(t).lower() for t in (situation.get("target_moves") or [])]
        if not targets:
            return {"verdict": "unmeasured",
                    "coaching": ("I cannot prove what wins here, so I will not "
                                 "mark your move either way."),
                    "evidence": {"reason": "no_provable_target"}}
        normalised = _as_uci(fen, played)
        if normalised and normalised.lower() in targets:
            return {"verdict": "met",
                    "coaching": ("That is the one. You found what the position "
                                 "was offering."),
                    "evidence": {"matched": normalised, "targets": targets}}
        shown = _as_san(fen, targets[0]) or targets[0]
        return {"verdict": "not_met",
                "coaching": (f"The move I can prove wins material here is "
                             f"{shown}. Yours may well be playable too — this "
                             f"position was about spotting that one."),
                "evidence": {"played": normalised or played, "targets": targets}}

    return {"verdict": "unmeasured",
            "coaching": "",
            "evidence": {"reason": "objective_not_gradeable"}}


def _as_uci(fen: Optional[str], move: str) -> Optional[str]:
    import chess
    try:
        board = chess.Board(str(fen or ""))
    except (ValueError, AssertionError):
        return None
    text = str(move or "").strip()
    try:
        parsed = chess.Move.from_uci(text.lower())
        if parsed in board.legal_moves:
            return parsed.uci()
    except ValueError:
        pass
    try:
        return board.parse_san(text).uci()
    except (ValueError, chess.InvalidMoveError, chess.IllegalMoveError,
            chess.AmbiguousMoveError):
        return None


def _as_san(fen: Optional[str], uci: str) -> Optional[str]:
    import chess
    try:
        board = chess.Board(str(fen or ""))
        return board.san(chess.Move.from_uci(str(uci).lower()))
    except (ValueError, AssertionError, chess.InvalidMoveError,
            chess.IllegalMoveError):
        return None


# ---------------------------------------------------------------------------
# recording the attempt (directive section 9, minimum persistence)
# ---------------------------------------------------------------------------
def attempt_record(user_id: str, situation: Mapping[str, Any], move: str,
                   graded: Mapping[str, Any], *, assistance: str = ASSIST_NONE,
                   seconds: Optional[float] = None,
                   session_id: Optional[str] = None) -> Dict[str, Any]:
    """The row written to `training_solve_attempts`.

    The five things section 9 asks be preserved, named here so the next reader
    can see them: the exact starting position (`fen`), the objective
    (`objective_key`), the source reference (`position_id`, the same
    `game_<id>_m<n>` form existing rows use, so it resolves without a
    migration), the actual attempt (`user_move`), and the assistance provided
    (`assistance`).

    `pattern_type` and `solved` keep their existing meaning so nothing that
    already reads this collection has to change.
    """
    from datetime import datetime, timezone

    verdict = graded.get("verdict")
    return {
        "user_id": user_id,
        "position_id": situation.get("position_id"),
        "user_move": str(move or ""),
        "user_move_uci": _as_uci(situation.get("fen"), move) or str(move or ""),
        "solved": verdict == "met",
        "time_taken_seconds": seconds if seconds is not None else 0,
        "pattern_type": situation.get("topic_key"),
        "attempted_at": datetime.now(timezone.utc).isoformat(),
        # added by objective_practice.v1
        "schema_version": SCHEMA_VERSION,
        "objective_key": situation.get("topic_key"),
        "fen": situation.get("fen"),
        "verdict": verdict,
        "assistance": assistance,
        "coach_said": graded.get("coaching"),
        "source_game_id": (situation.get("source") or {}).get("game_id"),
        "source_move_number": (situation.get("source") or {}).get("move_number"),
        "coach_session_id": session_id,
    }


__all__ = [
    "ASSIST_HINT",
    "ASSIST_NONE",
    "CANDIDATE_LIMIT",
    "NO_BOARD_SOURCE",
    "OBJECTIVES",
    "SCHEMA_VERSION",
    "PracticeObjective",
    "attempt_record",
    "grade_attempt",
    "position_reference",
    "practice_objective_for",
    "select_practice_situation",
]
