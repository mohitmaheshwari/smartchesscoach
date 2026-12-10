"""The beginner's first lessons, for a signed-in student on Home.

The same thirteen lessons, marking and records as the class link
(routes/academy.py, services/first_steps.py). The class link finds its student
by a secret token; here the student is whoever is signed in, and nothing the
browser sends can change that. A lesson belonging to anybody else is simply
not found.

A signed-in child who already has a class keeps that class: one record.
Everyone else gets lessons under their own id, with no class behind them.
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Mapping, Optional

from services import first_steps as fs

logger = logging.getLogger(__name__)

# What the student told us at sign-up. Someone learning the moves needs no
# level check to be told to start with the rook.
LEARNING = "learning_moves"


async def student_for(db, user: Mapping[str, Any]) -> Dict[str, Any]:
    """The student record whose lessons these are: always the signed-in one's."""
    from services import academy_service as svc

    uid = str(user["user_id"])
    linked = await db[svc.STUDENTS].find_one(
        {"child_user_id": uid, "deleted_at": None, "consent.status": "given"}, {"_id": 0})
    if linked and linked.get("child_user_id") == uid and linked.get("student_id"):
        return linked
    return {"student_id": f"me_{uid}", "child_user_id": uid, "academy_id": None,
            "display_name": "You", "first_steps": {}, "_own": True}


def own_level(sessions: List[Mapping[str, Any]], told: Optional[str]) -> Optional[int]:
    """Where a student with no class starts, from their own level check."""
    for s in reversed(sessions):
        if s.get("kind") == "placement" and s.get("finished_at"):
            return int((s.get("summary") or {}).get("level") or 0)
    return 0 if told == LEARNING else None


# What the diagnostic found -> the lesson about it.
LESSON_FOR = {"threat_response": "threats", "piece_safety": "loose_pieces", "mate_patterns": "checkmate",
              "opening": "opening_basics", "tactics": "captures"}
# Solving one of these alone shows more than the level check would.
KNOWS_THE_MOVES = ("threat_response", "piece_safety", "mate_patterns", "fork", "pin", "skewer", "tactics")


async def diagnostic(db, user_id: str) -> Dict[str, Any]:
    """What the diagnostic saw (services/diagnostic_reader.py), or nothing."""
    try:
        from services.diagnostic_reader import load_diagnostic_reading

        games = await db.games.count_documents({"user_id": user_id, "is_analyzed": True}, limit=10)
        return await load_diagnostic_reading(db, user_id, analyzed_games=games) or {}
    except Exception as exc:                                   # noqa: BLE001
        logger.info("home: no diagnostic to read (%s)", type(exc).__name__)
        return {}


async def _ready(db, user: Mapping[str, Any]):
    """(student, sessions, the lesson the diagnostic asks for or None)"""
    from routes import academy

    student = await student_for(db, user)
    sessions = await academy._sessions(student["student_id"])
    first = None
    if student.get("_own"):
        seen = await diagnostic(db, str(user["user_id"]))
        level = own_level(sessions, user.get("self_assessed_level"))
        if seen.get("leads"):
            # Shown more than once: one right tap on a yes/no question is a coin flip.
            alone = {i["key"] for i in seen.get("ideas") or [] if i.get("showed") == "alone" and i.get("sure")}
            if level is None and alone & set(KNOWS_THE_MOVES):
                level = max(fs.LEVEL_START)
            if level is not None:
                from services.diagnostic_teaching import weak

                first = next((LESSON_FOR[w["idea"]] for w in weak(seen) if w["idea"] in LESSON_FOR), None)
        student["first_steps"] = {"level": level} if level is not None else {}
    return student, sessions, first


def _summary(view: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """The end of a lesson, said to the student. The class page's own words
    are written to their coach and parent ("Asha now knows...")."""
    got = view.get("summary")
    if not got:
        return None
    if view.get("kind") == "placement":
        return {"say": got.get("say"), "next": got.get("next"), "passed": None, "rule": None, "all_done": False}
    cls = fs.class_by_id(view.get("class_id")) or {}
    if got.get("passed") and got.get("all_done"):
        say = f"You now know {cls.get('learnt')}. That was the last lesson, so it's time to play."
    elif got.get("passed"):
        say = f"You now know {cls.get('learnt')}. Next time I'll check it has stuck."
    else:
        say = f"The check at the end didn't go through yet. We'll do {str(cls.get('title') or 'it').lower()} once more."
    return {"say": say, "next": got.get("next"), "passed": got.get("passed"), "rule": got.get("rule"),
            "all_done": bool(got.get("all_done"))}


def for_home(view: Mapping[str, Any]) -> Dict[str, Any]:
    return {**view, "summary": _summary(view)}


async def lesson_state(db, user: Mapping[str, Any]) -> Dict[str, Any]:
    """Where this student is: the open lesson, or the next one drawn but not started.

    {"view", "state": "open" | "next" | "all_done", "passed", "sessions"}.
    Reads only. A lesson is written when the student first presses it.
    """
    from routes import academy

    student, sessions, first = await _ready(db, user)
    passed = [s.get("class_id") for s in sessions if s.get("kind") == "class" and s.get("passed")]
    open_ = next((s for s in reversed(sessions) if not s.get("finished_at")), None)
    if open_:
        begun = any((v or {}).get("tries") for v in (open_.get("item_state") or {}).values())
        return {"view": for_home(academy._session_view(open_)), "state": "open", "begun": begun,
                "passed": passed, "sessions": sessions}
    planned = academy.plan_class((student.get("first_steps") or {}).get("level"), sessions, first)
    if planned is None:
        return {"view": None, "state": "all_done", "passed": passed, "sessions": sessions}
    kind, class_id, title, refs = planned
    draft = {"session_id": None, "kind": kind, "class_id": class_id, "title": title, "items": refs,
             "index": 0, "item_state": {}}
    return {"view": for_home(academy._session_view(draft)), "state": "next", "begun": False,
            "passed": passed, "sessions": sessions, "asked": bool(first and class_id == first)}


async def start(db, user: Mapping[str, Any]) -> Dict[str, Any]:
    from routes import academy

    student, _, first = await _ready(db, user)
    return for_home(await academy.start_class(student, first))


async def answer(db, user: Mapping[str, Any], payload: Dict[str, Any]) -> Dict[str, Any]:
    from routes import academy

    student, _, _ = await _ready(db, user)
    got = await academy.answer_class(student, payload)
    return {**got, "session": for_home(got["session"])}


async def next_item(db, user: Mapping[str, Any], payload: Dict[str, Any]) -> Dict[str, Any]:
    from routes import academy

    student, _, _ = await _ready(db, user)
    return for_home(await academy.next_class(student, payload))


async def retry(db, user: Mapping[str, Any], payload: Dict[str, Any]) -> Dict[str, Any]:
    from routes import academy

    student, _, _ = await _ready(db, user)
    return for_home(await academy.retry_class(student, payload))
