"""The "Checks first" lesson: find every check, then choose the move.

Method (a proposal, for the reviewer): a restricted exercise in two steps.
  1. The student makes every check they can see on the board. Each one is
     marked, not played. "Done" ends the step. Graded exactly: the set of
     checks they made must equal every legal check, with no other move.
  2. Then they choose the move. Right when it is in the engine's accept set
     (data/lessons/checks_first.json, scripts/build_checks_first_lesson.py).
One position is one answer: right only when both steps are right on the first
try. "The idea" is on the page above every board, so every answer is with help
(help state "idea_named"), or "hint" when the hint was shown. This lesson alone
never makes the idea known (answer_memory.evidence_level).

Every chess fact the student reads comes from python-chess, the board provers
or the engine. The words in WORDS were drafted by an AI and need a reviewer's
OK; they hold no chess reason of their own.
"""

from __future__ import annotations

import hashlib
import json
import logging
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence

import chess

logger = logging.getLogger(__name__)

LESSON_PATH = Path(__file__).resolve().parent.parent / "data" / "lessons" / "checks_first.json"
TOPIC_KEY = "lesson:checks_first"
# The curriculum idea whose day-card slot links here: its idea sentence is
# this lesson's routine ("Before any other move, look at every check you
# have", data/daily_themes.json mate_in_one). A method choice, for review.
IDEA_ID = "theme:mate_in_one"
URL = "/lessons/checks-first"
SURFACE = "checks_first_lesson"
REF_KIND = "lesson"
HELP_IDEA = "idea_named"
HELP_HINT = "hint"

# AI-drafted wording, for the reviewer. {n}, {k}, {san} are filled from
# machine facts only.
WORDS = {
    "title": "Checks first",
    "idea": "Before you choose a move, find every check.",
    "routine": [
        "Find every check you have.",
        "For each check, look at what it attacks.",
        "Then choose your move.",
    ],
    "find_prompt": "Make every check you can find. Each one is marked, not played. Press Done when you have them all.",
    "hint": "You have {n} checks here.",
    "hint_none": "You have no checks here.",
    "found_all": "You found all {n} checks.",
    "found_some": "You found {k} of {n} checks. Here they all are.",
    "not_a_check": "{san} is not a check.",
    "choose_prompt": "Now choose your move.",
    "right": "Yes, that's the move.",
    "wrong": "Not this one. The move was {san}.",
}


NOT_READY = "This lesson is not ready yet."


class LessonNotReady(Exception):
    """The built lesson file is missing or unreadable (it is made by
    scripts/build_checks_first_lesson.py). The routes answer 503, not 500."""


def load_lesson() -> Dict[str, Any]:
    try:
        return _read_lesson()
    except (OSError, ValueError, KeyError) as exc:
        # Not cached: lru_cache keeps no exception, so the file is read again
        # on the next request once it exists.
        logger.warning("checks_first lesson file not ready at %s: %s", LESSON_PATH, exc)
        raise LessonNotReady(str(exc)) from exc


@lru_cache(maxsize=1)
def _read_lesson() -> Dict[str, Any]:
    lesson = json.loads(LESSON_PATH.read_text(encoding="utf-8"))
    if not lesson.get("positions"):
        raise ValueError("no positions")
    return lesson


async def card_ready(db, user_id: str) -> bool:
    """The day card links here while the built file has a position this
    student has not answered yet (daily_plan.lesson_link). No engine."""
    try:
        ids = {item_id(p) for p in load_lesson()["positions"]}
    except LessonNotReady:
        return False
    doc = await db.coaching_topics.find_one({"user_id": user_id, "topic_key": TOPIC_KEY},
                                            {"_id": 0, "events": 1}) or {}
    seen = {str((e.get("ref") or {}).get("id") or "") for e in doc.get("events") or ()
            if e.get("surface") == SURFACE}
    return bool(ids - seen)


def position(position_id: str) -> Optional[Dict[str, Any]]:
    return next((p for p in load_lesson()["positions"] if p["id"] == position_id), None)


def item_id(pos: Mapping[str, Any]) -> str:
    """Stable per board, so a rebuilt file never files an answer under another position."""
    return "checks_first:" + hashlib.sha256(pos["fen"].encode()).hexdigest()[:12]


def _tap(uci: str) -> str:
    """A tap is a from-square and a to-square. A promotion with check is one tap."""
    return str(uci or "").strip().lower()[:4]


def all_checks(board: chess.Board) -> List[chess.Move]:
    """Every legal move that gives check: direct, discovered, double, by
    promotion, by castling or en passant. python-chess decides, not a list."""
    return [m for m in board.legal_moves if board.gives_check(m)]


def check_taps(board: chess.Board) -> Dict[str, chess.Move]:
    """tap -> one move for it (the queen promotion when there are several)."""
    out: Dict[str, chess.Move] = {}
    for m in all_checks(board):
        key = m.uci()[:4]
        if key not in out or m.promotion == chess.QUEEN:
            out[key] = m
    return out


def grade_taps(fen: str, taps: Sequence[str]) -> Dict[str, Any]:
    """Exact: the taps must be every check and nothing else."""
    board = chess.Board(fen)
    checks = check_taps(board)
    tapped = []
    for t in taps or []:
        key = _tap(t)
        if len(key) == 4 and key not in tapped:
            tapped.append(key)
    found = [t for t in tapped if t in checks]
    wrong = [t for t in tapped if t not in checks]
    legal = {m.uci()[:4]: m for m in board.legal_moves}
    return {
        "complete": len(found) == len(checks) and not wrong,
        "found": len(found),
        "total": len(checks),
        "wrong": [{"uci": t, "san": board.san(legal[t]) if t in legal else None} for t in wrong],
        "checks": [{"uci": m.uci(), "san": board.san(m), "from": m.uci()[:2], "to": m.uci()[2:4]}
                   for _, m in sorted(checks.items())],
    }


def grade_move(pos: Mapping[str, Any], uci: str) -> bool:
    move = str(uci or "").strip().lower()
    accept = set(pos.get("accept") or [])
    # The board promotes to a queen; the file never accepts an under-promotion.
    return move in accept or (len(move) == 4 and move + "q" in accept)


def tap_words(result: Mapping[str, Any]) -> List[str]:
    out = []
    if result["complete"]:
        out.append(WORDS["found_all"].format(n=result["total"]))
    else:
        out.append(WORDS["found_some"].format(k=result["found"], n=result["total"]))
    for w in result["wrong"]:
        if w.get("san"):
            out.append(WORDS["not_a_check"].format(san=w["san"]))
    return out


def lesson_view() -> Dict[str, Any]:
    """What the page needs before any answer: no answers, no check lists."""
    lesson = load_lesson()
    return {
        "lesson": lesson["lesson"],
        "content_hash": lesson.get("content_hash"),
        "words": {k: WORDS[k] for k in ("title", "idea", "routine", "find_prompt", "choose_prompt")},
        "positions": [{"id": p["id"], "fen": p["fen"],
                       "orientation": "white" if chess.Board(p["fen"]).turn else "black"}
                      for p in lesson["positions"]],
    }


def hint(pos: Mapping[str, Any]) -> str:
    n = len(check_taps(chess.Board(pos["fen"])))
    return WORDS["hint"].format(n=n) if n else WORDS["hint_none"]


async def answer(db, user_id: str, position_id: str, *, taps: Sequence[str], move: str,
                 hint_shown: bool, now=None) -> Optional[Dict[str, Any]]:
    """Grade both steps and keep the answer in coach memory. None: no such position."""
    from services.answer_memory import record_answer

    pos = position(position_id)
    if pos is None:
        return None
    taps_result = grade_taps(pos["fen"], taps)
    move_right = grade_move(pos, move)
    correct = bool(taps_result["complete"] and move_right)
    help_state = HELP_HINT if hint_shown else HELP_IDEA
    written = await record_answer(db, user_id, TOPIC_KEY, item_id=item_id(pos), correct=correct,
                                  help_state=help_state, surface=SURFACE, ref_kind=REF_KIND, now=now)
    answer_san = pos["answer"]["san"]
    return {
        "correct": correct,
        "taps_complete": taps_result["complete"],
        "move_right": move_right,
        "help_state": help_state,
        "words": [WORDS["right"] if move_right else WORDS["wrong"].format(san=answer_san), pos["why"]],
        "answer": pos["answer"],
        "recorded": written,
    }
