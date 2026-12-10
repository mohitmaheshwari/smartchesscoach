"""Teach the idea first, puzzles later.

Mohit, 2026-12-10: a coach would not hand puzzles to a beginner who does not
know much. So when a focus starts, the student meets the idea in one sentence,
sees it in his own game, tries it there with help, and only then practises.

Nothing here is new machinery. The idea comes from
`services.principle_library`, the position and the grading from
`services.objective_practice`, the replayed moment from
`services.show_dont_ask_lesson`. This module puts them in order and remembers,
on the focus itself, that he has done it.
"""
from __future__ import annotations

import asyncio
import dataclasses
import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import chess

from services.objective_practice import (
    OBJECTIVES, PracticeObjective, _nameable_threat, practice_objective_for,
)

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# The idea has to be ON the board he is shown. A focus on tactics serves free
# pieces and checkmates, so teaching the fork there would stick a sentence on
# a position it is not about. A principle names its `position` in the library:
#
#   (none)      every position of its focus shows it
#   "example"   we cannot find it in his games yet, so it has only its example
#   anything else is a key of IDEA_POSITIONS below
#
# When his own games have no position, the principle's `example` is shown, and
# the student is told it is an example.
# ---------------------------------------------------------------------------


def _board(row: Mapping[str, Any]) -> Optional[chess.Board]:
    try:
        return chess.Board(str(row.get("fen_before")))
    except ValueError:
        return None


def _played(row: Mapping[str, Any], board: chess.Board) -> Optional[chess.Move]:
    try:
        move = chess.Move.from_uci(str(row.get("move_uci")))
    except ValueError:
        return None
    return move if move in board.legal_moves else None


def _landed_unguarded(row: Mapping[str, Any], _targets: Sequence[str]) -> bool:
    board = _board(row)
    move = _played(row, board) if board else None
    if move is None:
        return False
    board.push(move)
    return not board.attackers(not board.turn, move.to_square)


def _took_something(row: Mapping[str, Any], _targets: Sequence[str]) -> bool:
    board = _board(row)
    move = _played(row, board) if board else None
    return move is not None and board.is_capture(move)


def _king_in_danger(row: Mapping[str, Any], _targets: Sequence[str]) -> bool:
    return (_nameable_threat(row.get("fen_before")) or {}).get("threat_kind") == "mate_in_one"


def _proved(motif: str):
    def moves(row: Mapping[str, Any]) -> Optional[List[str]]:
        from services import tactic_opportunity

        board = _board(row)
        if board is None:
            return None
        finder = {"fork": tactic_opportunity.fork_moves,
                  "skewer": tactic_opportunity.skewer_moves}[motif]
        return [move.uci() for move in finder(board)] or None
    return moves


def _mates(row: Mapping[str, Any]) -> Optional[List[str]]:
    from services.tactic_opportunity import mate_in_one_moves

    board = _board(row)
    return ([move.uci() for move in mate_in_one_moves(board)] or None) if board else None


_TACTIC = OBJECTIVES["missed_tactic"]
IDEA_POSITIONS: Dict[str, PracticeObjective] = {
    "unguarded": dataclasses.replace(OBJECTIVES["piece_safety"], fits=_landed_unguarded),
    "capture": dataclasses.replace(OBJECTIVES["piece_safety"], fits=_took_something),
    "king": dataclasses.replace(OBJECTIVES["opponent_threats"], fits=_king_in_danger),
    "fork": dataclasses.replace(
        _TACTIC, question="One move here attacks two things at once. Can you find it?",
        selector={"tactic_opportunity.fork.coachable": True},
        target_moves=_proved("fork")),
    "line": dataclasses.replace(
        _TACTIC, question="Two of their pieces are on one line. Can you hit that line?",
        selector={"tactic_opportunity.skewer.coachable": True},
        target_moves=_proved("skewer")),
    "mate": dataclasses.replace(
        _TACTIC, question="Look at every check. One of them is checkmate. Can you find it?",
        selector={"tactic_opportunity.mate_in_one.coachable": True},
        target_moves=_mates),
}


def _objective(focus: Mapping[str, Any], teaching: Mapping[str, Any]
               ) -> Optional[PracticeObjective]:
    from services.principle_library import principle

    kind = (principle(teaching.get("principle_id")) or {}).get("position")
    return IDEA_POSITIONS.get(kind) if kind else practice_objective_for(focus.get("topic_key"))


def example_situation(principle_id: Optional[str], topic_key: Optional[str] = None
                      ) -> Optional[Dict[str, Any]]:
    """The library's own position for an idea, in the same shape as his."""
    from services.principle_library import principle

    row = principle(principle_id) or {}
    example = row.get("example")
    if not example:
        return None
    if example.get("answer"):
        objective = IDEA_POSITIONS.get(row.get("position")) or _TACTIC
    else:
        objective = practice_objective_for(row.get("practice_topic") or topic_key)
    if objective is None:
        return None
    answer = list(example.get("answer") or [])
    return {
        "topic_key": objective.topic_key,
        "position_id": EXAMPLE + row["id"],
        "fen": example["fen"],
        "to_move": "white" if " w " in example["fen"] else "black",
        "question": objective.question,
        "recall": example["show"],
        "played_before_uci": example.get("avoid"),
        "reply_uci": example.get("reply"),
        "target_moves": answer,
        "accepted_moves": [],
    }

_INTRO = {
    "next_idea": "Here is the next idea for you.",
    "doesnt_know": "Before the puzzles, here is the idea.",
    "didnt_see": "You may know this one. The hard part is doing it on every move.",
}
_NO_POSITION = "I don't have a good position for this yet, so go straight to practice."
EXAMPLE = "example_"
# The grader reads knights, bishops, rooks and queens, so ask for one.
_SAFE_SQUARE = ("Put a knight, bishop, rook or queen on a square where "
                "they can't win it.")


async def _focus(db, user_id: str) -> Tuple[Optional[Dict[str, Any]], Optional[Dict[str, Any]]]:
    from services.focus_bridge import get_active_focus_bundle

    focus = await get_active_focus_bundle(db, user_id)
    return focus, (focus or {}).get("teaching")


async def status(db, user_id: str) -> Dict[str, Any]:
    """Is there an idea waiting? Cheap: no position is looked for."""
    focus, teaching = await _focus(db, user_id)
    if not teaching:
        return {"pending": False}
    return {"pending": teaching.get("lesson_status") != "done",
            "topic_key": focus.get("topic_key"),
            "principle": teaching["principle"]}


async def build(db, user_id: str) -> Dict[str, Any]:
    focus, teaching = await _focus(db, user_id)
    if not teaching:
        return {"available": False}

    from services.area_practice_links import idea_practice_link
    from services.objective_practice import select_practice_situation

    topic = str(focus.get("topic_key") or "")
    intro = _INTRO["next_idea" if teaching["kind"] == "next_idea" else teaching["reason"]]
    out: Dict[str, Any] = {
        "available": True,
        "kind": teaching["kind"],
        "intro": intro,
        "principle": teaching["principle"],
        "not_when": teaching.get("not_when"),
        "position": None,
        "no_position": None,
    }
    try:
        objective = _objective(focus, teaching)
        situation = await select_practice_situation(
            db, user_id, focus, objective) if objective else {}
    except Exception as exc:                                   # noqa: BLE001
        logger.warning("focus_lesson: no position for %s (%s)", user_id, str(exc)[:120])
        situation = {}
    if situation.get("has_practice"):
        out["position"] = _position(situation)
    else:
        situation = example_situation(teaching["principle_id"], topic)
        if situation:
            out["position"] = _position(situation)
        else:
            out["no_position"] = _NO_POSITION
    try:
        out["next"] = await idea_practice_link(db, user_id, topic, teaching)
    except Exception as exc:                                   # noqa: BLE001
        logger.debug("focus_lesson: no practice link (%s)", exc)
        out["next"] = None
    return out


def _position(situation: Mapping[str, Any]) -> Dict[str, Any]:
    """The position, ready to show. The answer stays on the server."""
    example = situation["position_id"].startswith(EXAMPLE)
    safety = situation.get("topic_key") == "piece_safety"
    reply = situation.get("reply_uci")
    if safety and not example:
        from services.show_dont_ask_lesson import build_moment
        reply = (build_moment(situation["fen"], situation.get("played_before") or "")
                 or {}).get("reply_uci")
    return {
        "position_id": situation["position_id"],
        "from_your_game": not example,
        "fen": situation["fen"],
        "to_move": situation.get("to_move"),
        "shown_uci": situation.get("played_before_uci"),
        "reply_uci": reply,
        "line": situation.get("recall"),
        "question": _SAFE_SQUARE if safety else situation.get("question"),
    }


async def _stored_position(db, user_id: str, position_id: str,
                           objective: Optional[PracticeObjective]
                           ) -> Optional[Dict[str, Any]]:
    """The served position, re-read from his own games.

    The browser is never asked what the right answer is.
    """
    body, _, number = str(position_id or "").rpartition("_m")
    if not objective or not body.startswith("game_") or not number.isdigit():
        return None
    game_id = body[len("game_"):]
    row = await db.move_observations.find_one(
        {"user_id": user_id, "game_id": {"$in": [game_id, body]},
         "move_number": int(number), "fen_before": {"$type": "string"},
         **objective.selector},
        {"_id": 0, "fen_before": 1, "move_uci": 1, "tactic_opportunity": 1})
    if not row:
        return None
    return {"topic_key": objective.topic_key, "position_id": position_id,
            "fen": row["fen_before"], "played": row.get("move_uci"),
            "target_moves": objective.target_moves(row) or [],
            "source": {"game_id": game_id, "move_number": int(number)}}


async def attempt(db, user_id: str, position_id: str, move: str,
                  tries: int = 1) -> Optional[Dict[str, Any]]:
    """One guided try. None when the position is not one of his."""
    from services import objective_practice as op

    focus, teaching = await _focus(db, user_id)
    if not teaching:
        return None
    if str(position_id) == EXAMPLE + teaching["principle_id"]:
        situation = example_situation(teaching["principle_id"],
                                      str(focus.get("topic_key") or ""))
    else:
        situation = await _stored_position(db, user_id, position_id,
                                           _objective(focus, teaching))
    if situation is None:
        return None
    example = str(position_id).startswith(EXAMPLE)
    if situation["topic_key"] == "missed_tactic" and not example:
        wins = op._moves_that_actually_win(situation["fen"], situation["target_moves"])
        verdict = await asyncio.to_thread(op.endorse_target, situation["fen"], wins) if wins else {}
        if verdict.get("status") == "endorsed":
            situation["target_moves"] = [e["uci"] for e in verdict["endorsed"]]
            situation["accepted_moves"] = verdict["accepted"]
            situation["ranking"] = verdict["ranking"]
        else:
            situation["target_moves"] = wins

    graded = op.grade_attempt(situation, move)
    accepted = graded["verdict"] in ("met", "sound_alternative")
    said = graded.get("coaching") or ""
    if graded["verdict"] == "not_met" and situation["topic_key"] == "missed_tactic" and tries < 2:
        # The verdict names the move. He gets a nudge first.
        said = op.practice_hint(situation)
    elif graded["verdict"] == "not_met" and example and situation["target_moves"]:
        said = "The move is %s. Play it and see." % op._as_san(
            situation["fen"], situation["target_moves"][0])
    helped = op.ASSIST_HINT if tries > 1 else op.ASSIST_NONE
    try:
        # An example is not evidence about his own games, so it is not kept.
        if not example:
            await db.training_solve_attempts.insert_one(op.attempt_record(
                user_id, situation, move, graded, assistance=helped))
    except Exception as exc:                                   # noqa: BLE001
        logger.warning("focus_lesson: could not record (%s)", str(exc)[:120])
    return {"accepted": accepted, "verdict": graded["verdict"], "coaching": said}


async def finish(db, user_id: str) -> bool:
    """He has met the idea (or skipped it): from now on, practice."""
    from bson import ObjectId

    focus, teaching = await _focus(db, user_id)
    if not teaching or not focus.get("focus_id"):
        return False
    key = focus["focus_id"]
    result = await db.user_active_focus.update_one(
        {"_id": ObjectId(key) if ObjectId.is_valid(key) else key, "user_id": user_id},
        [{"$set": {"teaching": {"$mergeObjects": [
            {"$ifNull": ["$teaching", {}]},
            {"lesson_status": "done", "principle_id": teaching["principle_id"],
             "lesson_done_at": datetime.now(timezone.utc).isoformat()}]}}}])
    return bool(result.matched_count)
