"""Where an AI lesson lives, and what the day card reads.

Decision (coordinator, 16 Dec): no new collection. A lesson is kept on its own
topic in the existing coach memory, `coaching_topics` (topic key
lesson:ai:<need>), next to the answers answer_memory.record_answer writes.

coaching_topics keeps "no copy of an answer, a game, a move list or a score"
(coaching_relationship.py:9-12). So the stored lesson holds only pointers
(game + move number, endgame lesson key), the English, and the page links. No
FEN and no expected move: the delivering page resolves the position and grades
it server-side from the puzzle id (/lab/evaluate-move). finished_at is not
kept either: it is read from the answer events, one per step item.

lesson_for_today is what the day card calls (part D). It never reads
game_analyses.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timezone
from typing import Any, Dict, List, Mapping, Optional

from services import ai_lesson_builder as alb

COLLECTION = "coaching_topics"
TOPIC_PREFIX = "lesson:ai:"
STORED_VERSION = "ai_lessons.v1"


def lesson_id_for(need_key: str, built: datetime) -> str:
    """Per lesson, not per need: a second lesson on the same need is new."""
    return f"{need_key}:{built.date().isoformat()}"


def stored_lesson(lesson: Mapping[str, Any], built: datetime) -> Dict[str, Any]:
    """The part of a validated lesson that may live on a coach-memory topic."""
    steps = []
    for st in lesson.get("steps") or []:
        d = st.get("delivery") or {}
        steps.append({
            "item_id": f"{lesson['need_key']}:{st['candidate_id']}",
            "candidate_id": st["candidate_id"],
            "role": st.get("role"),
            "tool": d.get("tool"),
            "game_id": d.get("game_id"),
            "move_number": d.get("move_number"),
            "color": d.get("color"),
            "puzzle_id": d.get("puzzle_id"),
            "lesson_key": d.get("lesson_key"),
            "url": d.get("url"),
            "question": st.get("question"),
            "hint": st.get("hint"),
        })
    return {
        "version": STORED_VERSION,
        "builder_version": lesson.get("version"),
        "lesson_id": lesson_id_for(lesson["need_key"], built),
        "need_key": lesson["need_key"],
        "title": lesson.get("need_title"),
        "why": lesson.get("why"),
        # general words only (validated: no move, no square). The worked
        # example's verified "why" holds engine moves, so it is not kept here;
        # it is rebuilt from the game pointer when the step is served.
        "concept": (lesson.get("concept") or {}).get("text"),
        "built_at": built,
        "steps": steps,
    }


async def save_lesson(db, user_id: str, lesson: Mapping[str, Any],
                      now: Optional[datetime] = None) -> Optional[Dict[str, Any]]:
    """Keep a shown lesson on its topic. A lesson that was not shown (failed
    the board checks) is never stored."""
    if not user_id or not lesson.get("shown") or not lesson.get("need_key"):
        return None
    topic = alb.memory_topic_key(lesson["need_key"])
    now = now or datetime.now(timezone.utc)
    doc = stored_lesson(lesson, now)
    await db[COLLECTION].update_one(
        {"user_id": user_id, "topic_key": topic},
        {"$set": {"ai_lesson": doc, "updated_at": now},
         "$setOnInsert": {"user_id": user_id, "topic_key": topic, "created_at": now}},
        upsert=True,
    )
    return doc


def _answered_items(events: List[Mapping[str, Any]]) -> Dict[str, datetime]:
    """item id -> first time any answer to it was kept (any evidence level)."""
    out: Dict[str, datetime] = {}
    for ev in events or []:
        if not ev.get("answer"):
            continue
        item = str((ev.get("ref") or {}).get("id") or "")
        at = ev.get("at")
        if item and isinstance(at, datetime) and item not in out:
            out[item] = at
    return out


def day_card_entry(topic_doc: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    lesson = topic_doc.get("ai_lesson") or {}
    steps = lesson.get("steps") or []
    if not steps:
        return None
    answered = _answered_items(topic_doc.get("events") or [])
    # the worked example is shown, never answered: it opens the lesson but
    # does not hold it open
    asked = [s for s in steps if s.get("role") != "worked_example"] or steps
    pending = [s for s in asked if s.get("item_id") not in answered]
    finished_at = None if pending else max(answered[s["item_id"]] for s in asked)
    opened = any(s.get("item_id") in answered for s in asked)
    nxt = (steps[0] if not opened and steps[0].get("role") == "worked_example"
           else pending[0] if pending else asked[-1])
    why = str(lesson.get("why") or "")
    first = re.split(r"(?<=[.!?])\s", why, maxsplit=1)[0] if why else ""
    return {
        "lesson_id": lesson.get("lesson_id"),
        "title": lesson.get("title"),
        "text": first,
        "url": nxt.get("url"),
        "topic_key": topic_doc.get("topic_key"),
        "finished_at": finished_at,
        "steps_done": len(asked) - len(pending),
        "steps_total": len(asked),
    }


def _finished_on(finished_at: datetime, day: Any, tz_name: Optional[str]) -> bool:
    """Was the lesson finished on the student's local day? Uses the day card's
    own bounds (daily_plan.day_bounds_utc) so 00:00-05:30 IST is not the day
    before."""
    from services.daily_plan import day_bounds_utc, zone
    d = day if isinstance(day, date) else date.fromisoformat(str(day))
    start, end = day_bounds_utc(d, zone(tz_name))
    at = finished_at if finished_at.tzinfo else finished_at.replace(tzinfo=timezone.utc)
    return start <= at < end


async def lesson_for_today(db, user_id: str, day: Any, tz: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """The student's AI lesson for the day card, or None.

    Order: a lesson finished on this local day first (so its row can tick that
    day), then the newest unfinished lesson, else None. Reads only
    coaching_topics, by (user_id, topic_key) prefix."""
    if not user_id:
        return None
    docs = await db[COLLECTION].find(
        {"user_id": user_id, "topic_key": {"$regex": "^" + re.escape(TOPIC_PREFIX)},
         "ai_lesson": {"$exists": True}},
        {"_id": 0, "topic_key": 1, "ai_lesson": 1, "events": 1},
    ).to_list(length=50)
    entries = [e for e in (day_card_entry(d) for d in docs) if e]
    if not entries:
        return None

    def built(e):
        return str(e.get("lesson_id") or "").rsplit(":", 1)[-1]

    today = [e for e in entries if e["finished_at"] is not None and _finished_on(e["finished_at"], day, tz)]
    if today:
        return max(today, key=lambda e: e["finished_at"])
    open_ = [e for e in entries if e["finished_at"] is None]
    return max(open_, key=built) if open_ else None


async def lesson_items_for_puzzle(db, user_id: str, puzzle_id: str) -> List[Dict[str, str]]:
    """For the answer hooks (part M): which open AI-lesson steps does this
    find-the-better-move puzzle id belong to? Returns [{topic_key, item_id}];
    the caller passes each to answer_memory.record_answer with
    surface="ai_lesson", ref_kind="lesson"."""
    if not user_id or not puzzle_id:
        return []
    docs = await db[COLLECTION].find(
        {"user_id": user_id, "topic_key": {"$regex": "^" + re.escape(TOPIC_PREFIX)},
         "ai_lesson": {"$exists": True}},
        {"_id": 0, "topic_key": 1, "ai_lesson": 1},
    ).to_list(length=50)
    out = []
    for d in docs:
        for st in (d.get("ai_lesson") or {}).get("steps") or []:
            if st.get("puzzle_id") == puzzle_id:
                out.append({"topic_key": d["topic_key"], "item_id": st["item_id"]})
    return out


async def lesson_step_for_puzzle(db, user_id: str, puzzle_id: str) -> Optional[Dict[str, Any]]:
    """For "Find the better move": the AI-lesson practice step this puzzle id
    belongs to (newest lesson first), with its own question and hint, so the
    page asks what the lesson asks. None when it is not a lesson step."""
    if not user_id or not puzzle_id:
        return None
    docs = await db[COLLECTION].find(
        {"user_id": user_id, "topic_key": {"$regex": "^" + re.escape(TOPIC_PREFIX)},
         "ai_lesson": {"$exists": True}},
        {"_id": 0, "topic_key": 1, "ai_lesson": 1},
    ).to_list(length=50)
    docs.sort(key=lambda d: str((d.get("ai_lesson") or {}).get("built_at") or ""), reverse=True)
    for d in docs:
        lesson = d.get("ai_lesson") or {}
        asked = [s for s in lesson.get("steps") or [] if s.get("role") != "worked_example"]
        for i, st in enumerate(asked):
            if st.get("puzzle_id") == puzzle_id and st.get("question"):
                return {"lesson_id": lesson.get("lesson_id"), "title": lesson.get("title"),
                        "topic_key": d["topic_key"], "item_id": st.get("item_id"),
                        "question": st.get("question"), "hint": st.get("hint") or None,
                        "step": i + 1, "steps_total": len(asked)}
    return None
