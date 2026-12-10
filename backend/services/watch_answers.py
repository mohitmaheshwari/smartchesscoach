"""What the student did at a Watch stop, kept where a rebuild cannot wipe it.

Why this is its own store
-------------------------
Watch With Coach has never recorded an outcome. All 173 `watch_sessions` in
production, every user, are `status: "ready"` -- prepared, never anything
else (read 2026-12-10) -- and `POST /api/coach/watch/{game_id}/try` judged the
student's move and handed it back without saving it. So the coaching story
could never say "we watched a game together", and Progress had to report Watch
as still waiting.

Two places that already exist were the obvious homes, and both are wrong:

* the `watch_sessions` document itself. `scripts/watch_session_worker.py:193`
  writes a finished session with
  `db.watch_sessions.replace_one({"game_id": ...}, s, upsert=True)` -- the
  WHOLE document. Anything appended to it disappears the next time that game's
  lesson is rebuilt.
* `reply_check_responses`, which has exactly the right shape. But
  `GET /api/reply-check/evidence/{pos_id}` releases a position's answer key as
  soon as any row exists for that `position_id`, and `GET /responses` hands
  every row back to the page. A Watch try would unlock another feature's
  answer key for the same game and move.

So: one small collection, one row per student, game and stop, and the FIRST
answer is the one that is kept. A student who tries again until the engine
likes the move has tried again; `tries` says so, and the first answer is what
the coaching story reads.

Note what this is NOT. Watching, and having a go at a stop, is practice at a
position the coach chose -- a thing done together, not a thing done alone, and
never on its own a thing learnt.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Mapping, Optional, Sequence

logger = logging.getLogger(__name__)

COLLECTION = "watch_answers"

# What the stop judge (`services/watch_session/try_move.judge_try`) calls a
# move. "best" and "good" are the two that mean the student found it.
FOUND = ("best", "good")


async def record_try(db, user_id: str, game_id: str, ply: Any, san: str,
                     tier: Optional[str], *, now: Optional[datetime] = None) -> bool:
    """One row per student, game and stop. The first answer is kept.

    Never raises: the student's move has already been judged and shown to him,
    and failing to write the record must not turn that into an error.
    """
    try:
        ply_number = int(ply)
    except (TypeError, ValueError):
        return False
    if not str(user_id or "").strip() or not str(game_id or "").strip():
        return False
    key = {"user_id": user_id, "game_id": str(game_id), "ply": ply_number}
    try:
        await db[COLLECTION].update_one(
            key,
            {"$setOnInsert": {**key, "san": str(san or "")[:12],
                              "tier": str(tier or "") or None,
                              "at": now or datetime.now(timezone.utc)},
             "$inc": {"tries": 1}},
            upsert=True)
        return True
    except Exception as exc:                                       # noqa: BLE001
        logger.warning("watch answer not recorded for %s (%s)", game_id, str(exc)[:160])
        return False


async def answers_for(db, user_id: str, limit: int = 200) -> List[Dict[str, Any]]:
    """Every stop this student has answered, newest first."""
    return await db[COLLECTION].find(
        {"user_id": user_id},
        {"_id": 0, "game_id": 1, "ply": 1, "san": 1, "tier": 1, "tries": 1, "at": 1},
    ).sort("at", -1).to_list(limit)


def by_game(answers: Sequence[Mapping[str, Any]]) -> Dict[str, List[Mapping[str, Any]]]:
    out: Dict[str, List[Mapping[str, Any]]] = {}
    for row in answers:
        out.setdefault(str(row.get("game_id") or ""), []).append(row)
    return out


def went_through(stops: Any, answers: Sequence[Mapping[str, Any]]) -> bool:
    """Did he answer every stop in that game?

    Derived rather than reported by the page, so no new endpoint and no
    client signal is needed, and so "finished" cannot be claimed by a page
    that merely loaded.
    """
    plies = {int(s["ply"]) for s in (stops or [])
             if isinstance(s, Mapping) and str(s.get("ply") or "").lstrip("-").isdigit()}
    if not plies:
        return False
    answered = {int(a["ply"]) for a in answers if a.get("ply") is not None}
    return plies <= answered


def found_count(answers: Sequence[Mapping[str, Any]]) -> int:
    """How many of those first answers the engine called best or good."""
    return sum(1 for a in answers if str(a.get("tier") or "") in FOUND)
