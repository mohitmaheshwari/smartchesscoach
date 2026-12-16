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
from datetime import datetime, timezone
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
        "idea": lesson.get("idea"),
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
    pending = [s for s in steps if s.get("item_id") not in answered]
    finished_at = None if pending else max(answered[s["item_id"]] for s in steps)
    nxt = pending[0] if pending else steps[-1]
    why = str(lesson.get("why") or "")
    first = re.split(r"(?<=[.!?])\s", why, maxsplit=1)[0] if why else ""
    return {
        "lesson_id": lesson.get("lesson_id"),
        "title": lesson.get("title"),
        "text": first,
        "url": nxt.get("url"),
        "topic_key": topic_doc.get("topic_key"),
        "finished_at": finished_at,
        "steps_done": len(steps) - len(pending),
        "steps_total": len(steps),
    }


async def lesson_for_today(db, user_id: str, day: str) -> Optional[Dict[str, Any]]:
    """The student's current AI lesson for the day card, or None.

    Picks the newest unfinished lesson; a lesson finished today still shows
    (ticked), so the row does not vanish the moment it is done. Reads only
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

    open_ = [e for e in entries if e["finished_at"] is None]
    if open_:
        return max(open_, key=built)
    today = [e for e in entries if e["finished_at"].date().isoformat() == str(day)]
    return max(today, key=built) if today else None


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
