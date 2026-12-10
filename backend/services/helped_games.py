"""Games in which the coach pointed at the danger before the student moved.

A student who saves a knight after "I'm attacking your knight" was helped. That
game says nothing about whether they see it alone, so the counters that decide
a weakness is fading, or a lesson has worked, leave it out.
"""
from typing import Any, Dict, Mapping

# For a games query: {"user_id": ..., **NOT_HELPED}
NOT_HELPED: Dict[str, Any] = {"coach_helped": {"$ne": True}}


def coach_named_threats(session: Mapping[str, Any]) -> bool:
    """Whether the coach spoke about its threats in this game. Only a game
    started on the second page does, under the same test as
    services/unified_pwc_coaching_2.coach_threat_for_player."""
    return (
        session.get("pwc2") is True
        and session.get("experience_version") == "unified_v1"
        and (session.get("game_mode") or "coach") == "coach"
        and session.get("evidence_mode") != "checkpoint_unassisted"
    )
