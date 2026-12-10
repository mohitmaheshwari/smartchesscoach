"""What can teach each thing the diagnostic finds.

services/diagnostic_reader.py says what a student couldn't do yet. This says
where they can learn it, so nothing is ever named as "what we're working on"
with nowhere to work on it:

    puzzles            a practice page about that idea, checked not to be empty
    a lesson page      for the ideas that are not a tactic
    the one they missed, on Home's board, with the answer explained

An idea with none of the three is passed over for the next one they found
hard. Nothing is stored: the first is asked about again every time.

No engine and no AI. A missed position comes from `diagnostic_pool`, where
every legal move was already graded, or from the question bank.
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Mapping, Optional

import chess

logger = logging.getLogger(__name__)

PREFIX = "dx:"

# idea -> the puzzle page about it (routes/motif_drill.py, /training/theme/<topic>).
# The pages named "theme-..." explain the idea above the board.
PUZZLES = {
    "threat_response": "theme-defensive_move", "piece_safety": "piece_safety", "mate_patterns": "theme-mate_in_one",
    "fork": "theme-fork", "pin": "theme-pin", "skewer": "theme-skewer", "discovered_attack": "theme-discovered_attack",
    "tactics": "missed_tactic", "calculation": "theme-mate_in_two", "king_safety": "king_safety",
}
# idea -> (category, lesson) of an endgame lesson, or a page that is always there.
LESSONS = {"endgame": ("king_and_pawn", "king_centralization"), "winning_technique": ("basic_mates", "rook_mate")}
PAGES = {"opening": "/openings"}
# Still with nothing but the positions missed: "opponent_reply". With nothing at all: "piece_activity".

HINTS = {
    "threat_response": "Ask what their last move wants. Then look for a move that stops it.",
    "piece_safety": "Look at every piece on the board. Is there one that nobody is guarding?",
    "mate_patterns": "Look at every check. Does their king have anywhere to go?",
    "fork": "Look for one move that attacks two things at once.",
    "pin": "Look along the lines. Is one of their pieces standing in front of something bigger?",
    "skewer": "Look along the lines. Are two of their pieces standing one behind the other?",
    "discovered_attack": "Look for a piece that can step away and let the one behind it attack.",
    "opponent_reply": "Look at every check and every capture they have.",
    "calculation": "Start with the checks and captures. Then picture their answer before you move.",
    "endgame": "Picture their answer to your move before you play it.",
}
HINT = "Look at every check and every capture first."


def about(idea: Optional[str]) -> str:
    from services.diagnostic_reader import IDEAS

    return (IDEAS.get(str(idea or "")) or ("This idea",))[0]


def idea_of(position_id: Any) -> Optional[str]:
    """The idea a missed position belongs to, or None for any other position."""
    text = str(position_id or "")
    return text.split(":")[1] if text.startswith(PREFIX) and text.count(":") >= 2 else None


def idea_of_page(topic: Any) -> Optional[str]:
    return next((idea for idea, t in PUZZLES.items() if t == topic), None)


def weak(reading: Optional[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """What they found hard more than once, the one to teach first at the front."""
    reading = reading or {}
    found = reading.get("next") or {}
    if not reading.get("leads") or found.get("kind") != "lesson":
        return []
    rest = [{"idea": i["key"], "name": i.get("name"), "say": i.get("say"), "practice_href": i.get("practice_href")}
            for i in reading.get("ideas") or [] if i.get("weakness") and i.get("key") != found.get("idea")]
    return [dict(found)] + rest


# ---------------------------------------------------------------------------
# somewhere to go
# ---------------------------------------------------------------------------
async def practice(db, user_id: str, idea: str, practice_href: Optional[str] = None) -> Optional[Dict[str, str]]:
    """A page of puzzles about exactly this, with something on it."""
    from services.area_practice_links import _has_pool_supply
    from services.motif_drill_service import _rating_for
    from services.topic_practice_themes import mongo_query

    href = str(practice_href or "")
    if href.startswith("/training/pattern/") and await _has_pool_supply(db, user_id, href.rsplit("/", 1)[-1]):
        return {"href": href, "label": "Practise"}
    topic = PUZZLES.get(idea)
    query = mongo_query(topic, await _rating_for(db, user_id)) if topic else {}
    if query and await db.lichess_puzzles.count_documents(query, limit=1):
        return {"href": f"/training/theme/{topic}?count=5&from=today", "label": "Practise"}
    return None


def lesson(idea: str) -> Optional[Dict[str, str]]:
    if idea in PAGES:
        return {"href": PAGES[idea], "label": "Start"}
    if idea in LESSONS:
        from services.endgame_theory_service import get_lesson

        category, key = LESSONS[idea]
        if get_lesson(category, key):
            return {"href": f"/endgames/{category}/{key}", "label": "Start"}
    return None


async def _or_none(work, what: str):
    try:
        return await work
    except Exception as exc:                                   # noqa: BLE001
        logger.info("diagnostic teaching: no %s (%s)", what, type(exc).__name__)
        return None


async def link_for(db, user_id: str, idea: str, practice_href: Optional[str] = None) -> Optional[Dict[str, str]]:
    return await _or_none(practice(db, user_id, idea, practice_href), "puzzles") or lesson(idea)


async def pick(db, user_id: str, reading: Optional[Mapping[str, Any]]) -> Optional[Dict[str, Any]]:
    """The first hard thing we can teach: {idea, name, say, link}. None when there isn't one."""
    for row in weak(reading):
        link = await link_for(db, user_id, row["idea"], row.get("practice_href"))
        if link or await _or_none(missed_position(db, user_id, row["idea"]), "position"):
            return {**row, "link": link}
    return None


# ---------------------------------------------------------------------------
# the one they missed
# ---------------------------------------------------------------------------
async def missed_position(db, user_id: str, idea: str) -> Optional[Dict[str, Any]]:
    """The newest position they missed on this idea and haven't just had again."""
    from services.objective_practice import _attempt_history, position_is_resting

    history = await _attempt_history(db, user_id)
    for puzzle_id in await _missed_in_the_diagnostic(db, user_id, idea):
        if not position_is_resting(history.get(f"{PREFIX}{idea}:{puzzle_id}")):
            doc = await db.diagnostic_pool.find_one({"puzzle_id": puzzle_id}, {"_id": 0})
            got = _from_pool(doc, idea) if doc else None
            if got:
                return got
    for item in await _missed_questions(db, user_id, idea):
        if not position_is_resting(history.get(f"{PREFIX}{idea}:{item.item_id}")):
            got = _from_question(item, idea)
            if got:
                return got
    return None


async def _missed_in_the_diagnostic(db, user_id: str, idea: str) -> List[str]:
    sessions = await db.diagnostic_sessions.find(
        {"user_id": user_id, "version": 2},
        {"_id": 0, "attempts.concept": 1, "attempts.verdict": 1, "attempts.puzzle_id": 1, "attempts.attempted_at": 1},
    ).to_list(length=50)
    missed = [a for s in sessions for a in s.get("attempts") or []
              if a.get("concept") == idea and a.get("verdict") == "MISSING" and a.get("puzzle_id")]
    missed.sort(key=lambda a: str(a.get("attempted_at") or ""), reverse=True)
    return list(dict.fromkeys(str(a["puzzle_id"]) for a in missed))


async def _missed_questions(db, user_id: str, idea: str) -> List[Any]:
    from services.diagnostic_reader import _probe_idea

    rows = await db.diagnostic_probe_attempts.find(
        {"user_id": user_id, "verdict": "incorrect"}, {"_id": 0, "item_id": 1, "created_at": 1}).to_list(length=500)
    if not rows:
        return []
    from services.detector_probe import load_item_bank

    bank = load_item_bank()
    rows.sort(key=lambda r: str(r.get("created_at") or ""), reverse=True)
    items = [bank.get(i) for i in dict.fromkeys(r.get("item_id") for r in rows)]
    # A yes/no question has no move to find.
    return [i for i in items if i and i.task in ("opponent_reply", "board_move") and _probe_idea(i) == idea]


def _situation(idea: str, position_id: str, fen: str, line: List[str], right: List[str],
               theirs: bool = False) -> Optional[Dict[str, Any]]:
    from services.coaching_objective import _DIAGNOSTIC_TOPICS

    try:
        board = chess.Board(fen)
        if not line or chess.Move.from_uci(line[0]) not in board.legal_moves:
            return None
    except ValueError:
        return None
    mine = board.turn if not theirs else not board.turn
    return {"topic_key": _DIAGNOSTIC_TOPICS.get(idea, idea), "diagnostic": idea, "theirs": theirs,
            "position_id": f"{PREFIX}{idea}:{position_id}", "fen": fen, "student_color": chess.COLOR_NAMES[mine],
            "target_moves": [line[0]], "also_good": [u for u in right if u != line[0]], "line": line, "source": {}}


def _from_pool(doc: Mapping[str, Any], idea: str) -> Optional[Dict[str, Any]]:
    from services.diagnostic_service import frozen_diagnostic_grades_are_current

    if not frozen_diagnostic_grades_are_current(dict(doc)):
        return None
    line = [str(m) for m in doc.get("moves") or []]
    here = " ".join(str(doc.get("fen")).split()[:4])
    grades = next((g.get("grade_by_uci") or {} for g in doc["step_grades"]
                   if " ".join(str(g.get("fen") or "").split()[:4]) == here and line and g.get("solution_uci") == line[0]), None)
    if not grades:
        return None
    return _situation(idea, str(doc["puzzle_id"]), str(doc["fen"]), line,
                      [u for u, g in grades.items() if g.get("verdict") == "UNDERSTOOD"])


def _from_question(item: Any, idea: str) -> Optional[Dict[str, Any]]:
    answer = next((a for a in item.accept or () if len(a) in (4, 5) and a[0] in "abcdefgh" and a[1].isdigit()), None)
    return _situation(idea, str(item.item_id), item.fen, [answer], [], theirs=item.task == "opponent_reply") if answer else None


def grade(s: Mapping[str, Any], uci: str) -> Dict[str, Any]:
    """The same three answers services/objective_practice.py gives."""
    verdict = ("met" if uci == s["target_moves"][0] else
               "sound_alternative" if uci in (s.get("also_good") or []) else "not_met")
    return {"verdict": verdict, "coaching": ""}


# ---------------------------------------------------------------------------
# its words
# ---------------------------------------------------------------------------
def ask(s: Mapping[str, Any]) -> str:
    return "Play for them. What's their best answer?" if s.get("theirs") else "What would you play now?"


def recall(s: Mapping[str, Any]) -> str:
    if s.get("theirs"):
        return "You tried this one before. You've just moved, and now it's their turn."
    return f"You tried this one before. You have {str(s['student_color']).capitalize()}."


def hint(s: Mapping[str, Any]) -> str:
    return HINTS.get(str(s.get("diagnostic")), HINT)


def explain(s: Mapping[str, Any]) -> str:
    """What the answer does, read off its own line of moves. "" when there is nothing plain to say."""
    board = chess.Board(s["fen"])
    whose = "your" if s.get("theirs") else "their"
    took, sans = None, []
    for n, text in enumerate(s.get("line") or []):
        move = chess.Move.from_uci(text)
        if move not in board.legal_moves:
            break
        victim = board.piece_at(move.to_square)
        if n % 2 == 0 and took is None and victim and victim.piece_type != chess.PAWN:
            took = (n, chess.piece_name(victim.piece_type), chess.square_name(move.to_square))
        sans.append(board.san(move))
        board.push(move)
    if board.is_checkmate() and len(sans) % 2:
        return "It leads to checkmate." if len(sans) > 1 else ""
    if not took:
        return ""
    n, piece, square = took
    if n == 0:
        return f"It takes {whose} {piece}."
    if n == 2:
        return f"If they play {sans[1].rstrip('+#')}, you can take {whose} {piece} on {square}."
    return f"A few moves later, you can take {whose} {piece}."
