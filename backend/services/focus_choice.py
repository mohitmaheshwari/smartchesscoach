"""Is this really a weakness, or just a slip?

Mohit, 2026-12-10: even Magnus makes one-move blunders, and nobody tells him
to fix those. One or two bad games are bad form. So before a mistake becomes
"what to improve", it has to be something he does, not something that happened.

Two tests, and nothing here is newly measured:

  spread  It shows up in at least three of his last ten games. Below that it
          is the one or two bad games in the rule above.
  level   Where we have measured how often players of his level get this wrong
          (`player_behaviour_reading.PEER_RATES`), he must be clearly worse
          than them. This is the same check the coach plan already uses to
          decide whether a drill is owed; the focus simply never asked it.

For a board habit we have NOT measured by level, the two tests leave one hole:
a very strong player misses the odd tactic in three games of ten. At 1800 and
above that is not enough to call a weakness, so it stays a slip until we can
show he is worse than his level.

Read-only. Every query is bounded by his last few game ids.
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional, Sequence

from services import player_behaviour_reading as pbr

logger = logging.getLogger(__name__)

WEAKNESS = "weakness"
SLIP = "slip"
UNKNOWN = "unknown"

RECENT_GAMES = 10
# "One or two bad games" is bad form, so a habit needs a third.
MIN_GAMES_WITH_IT = 3

PIECE_SAFETY_KEY = "gap:piece_safety:destination_safety_exact"
UNMEASURED_AT_TOP = ("missed_tactic", "king_safety")


def judge(topic: str, *, level: str, games_seen: int, games_with_it: int,
          chances: int = 0, wrong: int = 0) -> Dict[str, Any]:
    """The rule itself, with the counts already read."""
    base = {"topic": topic, "level": level, "games_seen": games_seen,
            "games_with_it": games_with_it, "chances": chances, "wrong": wrong,
            "worse_than_level": False}
    if games_seen < MIN_GAMES_WITH_IT:
        return {**base, "verdict": UNKNOWN, "because": "too_few_recent_games"}
    if games_with_it < MIN_GAMES_WITH_IT:
        return {**base, "verdict": SLIP, "because": "only_a_bad_game_or_two"}
    if topic == "piece_safety" and chances >= pbr.MIN_CHANCES:
        if pbr.needs_drill(PIECE_SAFETY_KEY, wrong, chances, level):
            return {**base, "verdict": WEAKNESS, "worse_than_level": True,
                    "because": "worse_than_players_of_his_level"}
        return {**base, "verdict": SLIP, "because": "normal_for_his_level"}
    if level == "advanced" and topic in UNMEASURED_AT_TOP:
        return {**base, "verdict": SLIP, "because": "strong_player_not_shown_worse"}
    return {**base, "verdict": WEAKNESS, "because": "keeps_happening"}


async def _recent_game_ids(db, user_id: str, limit: int) -> List[str]:
    rows = await db.games.find(
        {"user_id": user_id, "is_analyzed": True, "played_at_utc": {"$ne": None}},
        {"_id": 0, "game_id": 1},
    ).sort("played_at_utc", -1).to_list(length=limit)
    return [str(r["game_id"]) for r in rows if r.get("game_id")]


async def _piece_safety_by_game(db, user_id: str, ids: Sequence[str]) -> List[Dict[str, Any]]:
    """Per game: how often he faced the decision and how often it went wrong.

    The same three fields the drill bar counts (quality_id, eligible, fires),
    so the number is comparable with the peer rate it is tested against.
    """
    return await db.move_observations.aggregate([
        {"$match": {"user_id": user_id, "game_id": {"$in": list(ids)},
                    "destination_safety_exact.quality_id": PIECE_SAFETY_KEY,
                    "destination_safety_exact.eligible": True}},
        {"$group": {"_id": "$game_id", "chances": {"$sum": 1},
                    "wrong": {"$sum": {"$cond": [
                        {"$eq": ["$destination_safety_exact.fires", True]}, 1, 0]}}}},
    ]).to_list(length=len(ids))


async def _games_with_topic(db, user_id: str, topic: str, ids: Sequence[str]) -> int:
    from services.detector_quality import authorized_gap_subtypes, enforcement_enabled

    query: Dict[str, Any] = {"user_id": user_id, "game_id": {"$in": list(ids)},
                             "missed_pattern": topic}
    if enforcement_enabled():
        query["subtype"] = {"$in": list(authorized_gap_subtypes(topic))}
    return len(await db.move_observations.distinct("game_id", query))


async def _games_with_clock_trouble(db, user_id: str, ids: Sequence[str]) -> int:
    from services.game_outcome import user_lost
    from services.primary_weakness_picker import TIME_MANAGEMENT_FLAGS

    games = set(await db.move_observations.distinct("game_id", {
        "user_id": user_id, "game_id": {"$in": list(ids)},
        "time_flag": {"$in": list(TIME_MANAGEMENT_FLAGS)}}))
    async for game in db.games.find(
        {"user_id": user_id, "game_id": {"$in": list(ids)}, "termination": "timeout"},
        {"_id": 0, "game_id": 1, "result": 1, "user_color": 1, "termination": 1},
    ):
        if user_lost(game):
            games.add(str(game.get("game_id")))
    return len(games)


async def check(db, user_id: str, topic: str, level: str) -> Dict[str, Any]:
    """`judge`, with the reads done. UNKNOWN when it cannot be read."""
    try:
        ids = await _recent_game_ids(db, user_id, RECENT_GAMES)
        if len(ids) < MIN_GAMES_WITH_IT:
            return judge(topic, level=level, games_seen=len(ids), games_with_it=0)
        if topic == "piece_safety":
            rows = await _piece_safety_by_game(db, user_id, ids)
            return judge(topic, level=level, games_seen=len(ids),
                         games_with_it=sum(1 for r in rows if r.get("wrong")),
                         chances=sum(int(r.get("chances") or 0) for r in rows),
                         wrong=sum(int(r.get("wrong") or 0) for r in rows))
        if topic == "time_management":
            with_it = await _games_with_clock_trouble(db, user_id, ids)
        else:
            with_it = await _games_with_topic(db, user_id, topic, ids)
        return judge(topic, level=level, games_seen=len(ids), games_with_it=with_it)
    except Exception as exc:                                   # noqa: BLE001
        logger.warning("focus_choice: could not check %s for %s (%s)",
                       topic, user_id, str(exc)[:120])
        return {"topic": topic, "level": level, "verdict": UNKNOWN,
                "because": "could_not_read", "worse_than_level": False}


async def ideas_already_taught(db, user_id: str) -> List[str]:
    rows = await db.user_active_focus.find(
        {"user_id": user_id, "teaching.principle_id": {"$exists": True}},
        {"_id": 0, "teaching.principle_id": 1},
    ).to_list(length=200)
    return [r["teaching"]["principle_id"] for r in rows
            if (r.get("teaching") or {}).get("principle_id")]


async def next_idea(db, user_id: str, level: str) -> Optional[Dict[str, Any]]:
    """The next idea for his level, as something a focus can hold.

    Never a claim about him: he is not told he is bad at it.
    """
    from services import principle_library as lib
    from services.detector_quality import topic_can_be_planned

    for row in lib.next_ideas(level, await ideas_already_taught(db, user_id)):
        topic = row["practice_topic"]
        if not topic_can_be_planned(topic):
            continue
        carrier = lib.habit_for_focus(topic)
        return {
            "topic": topic,
            "principle_id": row["id"],
            "principle": row["say"],
            "title": row.get("title"),
            "subtype": carrier["detector"].split(":")[-1] if carrier else None,
        }
    return None


__all__ = ["SLIP", "UNKNOWN", "WEAKNESS", "check", "judge", "next_idea"]
