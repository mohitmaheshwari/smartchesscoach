"""The Home dashboard (chessguru_tasks/HOME_AND_MY_COACH/scope.md, piece 5).

Home 1 as a dashboard: the greeting, rating and goal, today's coaching, and
the way into My Coach, where the talk lives. It reads Home 3's answer
(home_three.page) under its own surface name and does not show the talk, so
coach memory does not record the talk as presented here. Two folded extras
are added, both read-only:

  clock_advice  Home 1's signed "what to play" line, word for word
                (docs/home_behaviour_and_clock_scope.md), only for a clock
                the student still plays: one of their newest 10 games.
                Home 1's behaviour line stays off (3f309e9fa).
  watchlist     the game topics coach memory is watching (its WEEK
                contract), each with what this week's games showed. The
                same rules as Home 3's week line, so the two never disagree.

No new store. A new route beside /home; /home is not touched.
"""
import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Mapping, Optional, Sequence

from services import home_three

logger = logging.getLogger(__name__)

SURFACE = "home_dashboard"


async def page(db, user: Mapping[str, Any], tz: Optional[str], store: bool = True) -> Dict[str, Any]:
    user_id = str(user.get("user_id"))
    out = await home_three.page(db, user, tz, store=store, surface=SURFACE, present_talk=False)
    # The talk lives on My Coach. Not sent, so nothing here can show it
    # without it being recorded as presented.
    out.pop("conversation", None)
    out["clock_advice"] = await clock_line(db, user_id)
    out["watchlist"] = await watchlist(db, user_id)
    return out


# --------------------------------------------------------------------------
# Before your next game: which clock to play
# --------------------------------------------------------------------------
RECENT_CLOCK_GAMES = 10   # "a time control he really plays now" (coordinator, 14 Dec)


def recent_clocks(rows: Sequence[Mapping[str, Any]], most: int = RECENT_CLOCK_GAMES) -> set:
    """The clocks of the newest `most` games, as play_advice names them.
    `rows` are play_advice.clock_rows: analysed, unanalysed and skipped games."""
    from services.coaching_relationship import _when
    from services.play_advice import clock_name

    dated = [(r, _when(r.get("at"))) for r in rows]
    dated = sorted((x for x in dated if x[1]), key=lambda x: x[1], reverse=True)[:most]
    return {clock_name(*r["clock"]) for r, _ in dated}


def clock_for_now(advice: Optional[Mapping[str, Any]], recent: set) -> Optional[Dict[str, Any]]:
    """The advice as Home 1 says it, only when a clock it names is one of
    the newest games' clocks: advice about a clock they left is not advice."""
    if not advice or not advice.get("headline"):
        return None
    if not any(c in recent for c in advice.get("clocks") or []):
        return None
    return {"headline": advice["headline"], "detail": advice.get("detail")}


async def clock_line(db, user_id: str) -> Optional[Dict[str, Any]]:
    from services import play_advice as pa
    from services import player_coach_file as pcf

    try:
        advice = (await pcf.home_lines(db, user_id)).get("clock_advice")
        if not advice:
            return None
        games = await db.games.find({"user_id": user_id}, {"_id": 0, **{k: 1 for k in (
            "game_id", "pgn", "result", "user_color", "game_outcome", "termination",
            "played_at_utc", "is_analyzed")}}).sort("played_at_utc", -1) \
            .limit(RECENT_CLOCK_GAMES).to_list(None)
        skipped = await db.skipped_game_records.find({"user_id": user_id}, pcf._SKIPPED_FIELDS) \
            .sort("played_at_utc", -1).limit(RECENT_CLOCK_GAMES).to_list(None)
        return clock_for_now(advice, recent_clocks(pa.clock_rows(games, skipped)))
    except Exception as exc:                                   # noqa: BLE001
        logger.warning("home_dashboard: clock line unread (%s)", str(exc)[:160])
        return None


# --------------------------------------------------------------------------
# The watchlist: what the coach is watching, and what the games showed
# --------------------------------------------------------------------------
# What this week's own games showed, in words (brief section 33: connect the
# watchlist to new evidence, never only "the coach is watching"). No numbers.
WATCH_WORDS = {
    "applied": "Going better in your games this week.",
    "repeated": "It came back in your games this week.",
    "mixed": "Kept in some of this week's games, missed in others.",
    "no_chance": "It did not come up in this week's games.",
    "too_early": "It came up in this week's games. Too early to tell.",
    None: "No new games of yours read for it this week.",
}


def watch_words(item: Mapping[str, Any], verdict: Optional[str]) -> str:
    """The evidence line for one watched topic. "Going better" and "came
    back" only when carry_verdict says so; below its rules, "too early"."""
    if verdict in ("applied", "repeated"):
        return WATCH_WORDS[verdict]
    shown = item.get("games_showed") if item.get("this_week") else None
    if shown in ("applied", "repeated"):
        return WATCH_WORDS["too_early"]
    return WATCH_WORDS.get(shown, WATCH_WORDS[None])


async def watchlist(db, user_id: str, now: Optional[datetime] = None) -> List[Dict[str, str]]:
    """The game topics on coach memory's watchlist (not postponed, not
    lessons), in its own order, each with its evidence line. [] when
    nothing is watched or memory is unread."""
    from services import coaching_relationship as cr

    now = now or datetime.now(timezone.utc)
    try:
        topics = await cr.read_topics(db, user_id)
        out = []
        for item in cr.week_carry(topics, now).get("carry") or []:
            if item.get("part") != "fix" or item.get("postponed"):
                continue
            title = home_three.carry_title(item.get("key"))
            if not title:
                continue
            verdict = await home_three.carry_verdict(db, user_id, item, topics, now)
            out.append({"key": str(item["key"]), "title": title, "line": watch_words(item, verdict)})
        return out
    except Exception as exc:                                   # noqa: BLE001
        logger.warning("home_dashboard: watchlist unread (%s)", str(exc)[:160])
        return []
