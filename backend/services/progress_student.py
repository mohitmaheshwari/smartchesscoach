"""What the coach knows about this student, and what is changing.

docs/north_star_coach_scope.md, Milestone E. /progress used to open on counts
(services/progress_chances.py), which are true and answer a question no
student asks first. It now opens on the relationship: the one thing the coach
is working on with him, why, what has happened in his own games since, and
what he does well.

This module composes readers that already exist. It stores nothing and decides
nothing about what he should work on:

  working on   services.coaching_objective.active_objective (the one source
               Home and Learn also read, so the three cannot disagree)
  since then   games by `played_at_utc`, read through `move_observations`
  practice     training_solve_attempts, learning_sessions, plan_activity
  strengths    services.objective_practice.recent_strengths and the peer
               comparison in services.player_coach_file.student_read
  other habits player_coach_files.progress, as counts only

EACH SOURCE STANDS ALONE. `_safe` wraps every read, so one failing store costs
its own section and nothing else, and an empty store is never mistaken for an
empty student. In particular "his coach file holds no games" hides nothing: a
student can have practice and strengths without it.

Two rules about change:

1. A completed activity is never reported as improvement. Studying, practising
   with help, practising alone and doing it in a real game are four separate
   rows, and only his own games can fill the fourth.

2. Too few games is an answer. `verdict_on_change` compares two windows only
   when both hold ENOUGH_GAMES, and "about the same" may only be said when the
   window could have shown the mistake being halved. Otherwise it is "not
   enough games yet".
"""
from __future__ import annotations

import asyncio
import logging
import math
from datetime import datetime, timezone
from typing import Any, Awaitable, Dict, List, Mapping, Optional, Sequence, Tuple

from db_filters import ACTIVE_GAMES_FILTER

logger = logging.getLogger(__name__)

SCHEMA_VERSION = "progress_student.v2"

# Games each side of the start date before a comparison is attempted. The same
# 20 that services.player_coach_habit.PROGRESS_NOW already uses for "now".
ENOUGH_GAMES = 20
# There was a second floor here, 30 chances, which held the count back until
# the games were big enough. Removed 2026-12-10: Mohit ruled that a coach
# forms an impression from what is in front of them and revises it, so the
# page says what it has seen from the first game. ENOUGH_GAMES stays, because
# it guards a sentence that ASSERTS a change, and that one must be true.
# How far back "before we started" reaches. Wide on purpose: the objective was
# picked BECAUSE the recent games looked bad, so a short baseline would make
# ordinary luck afterwards look like improvement.
BEFORE_GAMES = 120
SINCE_GAMES = 300
WHY_GAMES = 20
# Two-sided 5%, and 80% power to see the mistake halved.
Z_CHANGE = 1.96
Z_POWER = 0.84
WORTH_SEEING = 0.5

# Only this measure has a published eligible/fires contract and a base rate.
# The threat counts are honest counts that nobody has graded on our players'
# own games, so they are shown and never turned into a verdict
# (docs/progress_page_scope.md, section 4b).
VERDICT_ALLOWED = frozenset({"piece_safety"})

# An objective's name is services.coaching_objective's, so Home, Learn and this
# page say the same one. These are only the topics that list does not name.
_OTHER_TITLES = {
    "opponent_threats": "Seeing what they threaten",
    "fork": "Spotting forks",
    "pin": "Spotting pins",
    "skewer": "Spotting skewers",
    "opening_knowledge": "Getting your pieces out first",
}

# Practice patterns and lesson skills that belong to each topic.
_PRACTICE_KEYS = {"king_safety": ("king_safety", "opponent_threats")}
_LESSON_SKILLS = {
    "piece_safety": ("piece_safety_simple_hang", "piece_safety"),
    "fork": ("missed_tactic_missed_fork",),
    "pin": ("missed_tactic_missed_pin",),
    "skewer": ("missed_tactic_missed_skewer",),
    "missed_tactic": ("missed_tactic_missed_fork", "missed_tactic_missed_pin",
                      "missed_tactic_missed_skewer", "missed_tactic"),
}


# --------------------------------------------------------------------------
# small helpers
# --------------------------------------------------------------------------
async def _safe(name: str, read: Awaitable[Any]) -> Tuple[bool, Any]:
    """One source, on its own. (loaded?, value)."""
    try:
        return True, await read
    except Exception as exc:                                   # noqa: BLE001
        logger.warning("progress_student: %s unavailable (%s)", name, str(exc)[:160])
        return False, None


def _when(value: Any) -> Optional[datetime]:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _day(when: Optional[datetime]) -> Optional[str]:
    return f"{when.day} {when:%B}" if when else None


def _n(count: int, one: str) -> str:
    if one == "time" and count in (1, 2):
        return "once" if count == 1 else "twice"
    return f"{count} {one if count == 1 else one + 's'}"


def _game_link(game_id: Any, move_number: Any) -> Optional[str]:
    if not game_id:
        return None
    return f"/game/{game_id}" + (f"?move={move_number}" if move_number else "")


def title_for(objective: Mapping[str, Any]) -> str:
    from services.coaching_objective import objective_title

    topic = str(objective.get("topic_key") or "")
    return (str(objective.get("title") or "").strip()
            or objective_title(topic)
            or _OTHER_TITLES.get(topic)
            or str(objective.get("habit_label") or "").strip()
            or "What we are working on")


def is_next_idea(objective: Optional[Mapping[str, Any]]) -> bool:
    """The coach is teaching him something new, not fixing something he gets
    wrong (`objective.teaching`, from services.focus_choice). His mistakes are
    not counted under it, and nothing says it is going better or worse.

    A focus the diagnostic chose is one of these whatever `teaching` says. It
    reaches a student with under ten analysed games (services.coaching_objective
    active_objective, home-brain), so the thing it names has not been seen going
    wrong in his games at all -- a few diagnostic answers are not a habit, and
    "what we are working on" would be a claim about a history he does not have.
    `chosen_from` is the field that says so, and `since: None` that nothing has
    been worked on yet.
    """
    got = objective or {}
    if got.get("chosen_from") == "diagnostic" and not got.get("since"):
        return True
    return (got.get("teaching") or {}).get("kind") == "next_idea"


# --------------------------------------------------------------------------
# how often it goes wrong: one counter per topic
# --------------------------------------------------------------------------
def _measure(topic: Optional[str]) -> Optional[Dict[str, Any]]:
    """Which rows of move_observations are chances, and which are misses.

    None is a real answer: some things the coach works on leave no trace this
    codebase can count, and the page says so instead of counting something
    nearby.
    """
    if topic == "piece_safety":
        return {"query": {"destination_safety_exact.eligible": True},
                "miss": {"$eq": ["$destination_safety_exact.fires", True]}}
    if topic in ("king_safety", "opponent_threats"):
        return {"query": {"$or": [{"responded_to_threat": True},
                                  {"ignored_opponent_threat": True}]},
                "miss": {"$eq": ["$ignored_opponent_threat", True]}}
    if topic == "missed_tactic":
        return {"query": {"tactic_opportunity": {"$type": "object"}},
                "miss": {"$or": [
                    {"$eq": ["$tactic_opportunity.free_material.coachable", True]},
                    {"$eq": ["$tactic_opportunity.mate_in_one.coachable", True]}]}}
    if topic in ("fork", "pin", "skewer"):
        return {"query": {},
                "miss": {"$and": [{"$eq": ["$missed_pattern", "missed_tactic"]},
                                  {"$eq": ["$subtype", f"missed_{topic}"]}]}}
    return None


def count_pipeline(user_id: str, game_ids: Sequence[str],
                   measure: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """One row per game. Grouped on the server: only counts come back."""
    return [
        {"$match": {"user_id": user_id, "game_id": {"$in": list(game_ids)},
                    **measure["query"]}},
        {"$group": {
            "_id": "$game_id",
            "chances": {"$sum": 1},
            "missed": {"$sum": {"$cond": [measure["miss"], 1, 0]}},
            "first_miss": {"$min": {"$cond": [measure["miss"], "$move_number", None]}},
        }},
    ]


def _totals(games: Sequence[Mapping[str, Any]]) -> Tuple[int, int]:
    return sum(g["chances"] for g in games), sum(g["missed"] for g in games)


def _rate_and_variance(games: Sequence[Mapping[str, Any]]) -> Tuple[float, float]:
    """Misses per chance, and its variance with whole games as the unit.

    Moves inside one game are not independent of each other: a bad day is many
    bad moves. Treating each move as its own sample would call ordinary luck a
    change.
    """
    n = len(games)
    chances, missed = _totals(games)
    rate = missed / chances
    spread = sum((g["missed"] - rate * g["chances"]) ** 2 for g in games)
    return rate, spread * n / (n - 1) / (chances ** 2)


def verdict_on_change(before: Sequence[Mapping[str, Any]],
                      since: Sequence[Mapping[str, Any]]) -> str:
    """"steadier" / "slipping" / "no_clear_change" / "not_enough"."""
    before = [g for g in before if g.get("chances")]
    since = [g for g in since if g.get("chances")]
    if len(before) < ENOUGH_GAMES or len(since) < ENOUGH_GAMES:
        return "not_enough"
    was, var_was = _rate_and_variance(before)
    now, var_now = _rate_and_variance(since)
    error = math.sqrt(var_was + var_now)
    if error <= 0:
        return "not_enough"
    if abs(now - was) >= Z_CHANGE * error:
        return "steadier" if now < was else "slipping"
    # Nothing showed. Only call that a finding if something could have.
    could_see = (Z_CHANGE + Z_POWER) * error <= WORTH_SEEING * was
    return "no_clear_change" if could_see else "not_enough"


def count_sentence(topic: str, where: str, games: Sequence[Mapping[str, Any]]) -> Optional[str]:
    """What was counted, as a fact: how often it came up, and how often it went
    wrong. One without the other says nothing. No verdict.

    A zero is worded as what the coach SAW. The counters are narrower than the
    idea (no pawn or king moves in piece safety, only a free piece or a mate
    in one in tactics), so "you never did it" would claim more than was read.
    """
    chances, missed = _totals(games)
    if not chances:
        return None
    if topic == "time_management":
        return (f"{where} you lost {_n(missed, 'game')} on the clock." if missed
                else f"{where} you did not lose one on the clock.")
    if topic == "piece_safety":
        seen = f"{where} you put a piece where it could be taken {_n(chances, 'time')}"
        if not missed:
            return f"{seen}, and it was fine." if chances == 1 else f"{seen}, and it was fine each time."
        if missed == chances:
            return f"{seen}, and it would have cost you." if chances == 1 else (
                f"{seen}, and it would have cost you each time.")
        fine = chances - missed
        return (f"{seen}. It was fine {_n(fine, 'time')}, and {_n(missed, 'time')} it would have cost you.")
    if topic in ("king_safety", "opponent_threats"):
        seen = f"{where} I saw them threaten something {_n(chances, 'time')}"
        return f"{seen}, and {missed} got past you." if missed else f"{seen}, and you answered it."
    hit = sum(1 for g in games if g["missed"])
    # Nearly every move is a chance here, so the games are what it is out of.
    often = "" if len(games) == 1 else " in all of them" if hit == len(games) else f" in {hit} of them"
    if topic == "missed_tactic":
        return (f"{where} you walked past something you could have won{often}." if hit
                else f"{where} I did not see you walk past anything you could have won.")
    return (f"{where} you missed a {topic}{often}." if hit
            else f"{where} I did not see you miss a {topic}.")


# --------------------------------------------------------------------------
# readers
# --------------------------------------------------------------------------
async def _games_count(db, user_id: str) -> Dict[str, int]:
    total, read = await asyncio.gather(
        db.games.count_documents({"user_id": user_id, **ACTIVE_GAMES_FILTER}),
        db.games.count_documents({"user_id": user_id, **ACTIVE_GAMES_FILTER, "is_analyzed": True}),
    )
    being_read = 0
    if total > read:
        # Only games really in the queue. "Your games are being read" must not
        # be said about a game nobody has queued.
        being_read = await db.analysis_queue.count_documents(
            {"user_id": user_id, "status": {"$in": ["pending", "processing"]}})
    return {"imported": total, "read": read, "being_read": being_read}


_GAME = {"_id": 0, "game_id": 1, "played_at_utc": 1, "termination": 1, "result": 1,
         "user_color": 1}
# Games against the coach are played with the coach talking, so they can never
# count as doing it alone. They carry platform "coach" (routes/coach_play.py).
_OWN_GAMES = {**ACTIVE_GAMES_FILTER, "is_analyzed": True, "platform": {"$ne": "coach"}}


async def _own_games(db, user_id: str, since: Optional[datetime]) -> Dict[str, List[Dict[str, Any]]]:
    """His own games either side of the day the coach started, newest first."""
    async def read(played: Dict[str, Any], limit: int) -> List[Dict[str, Any]]:
        return await (db.games.find({"user_id": user_id, **_OWN_GAMES, "played_at_utc": played}, _GAME)
                      .sort("played_at_utc", -1).limit(limit).to_list(limit))

    if since is None:
        return {"since": [], "before": await read({"$ne": None}, BEFORE_GAMES)}
    after, before = await asyncio.gather(
        read({"$gte": since}, SINCE_GAMES), read({"$lt": since}, BEFORE_GAMES))
    return {"since": after, "before": before}


async def _counts(db, user_id: str, topic: str,
                  games: Mapping[str, Sequence[Mapping[str, Any]]]) -> Optional[Dict[str, Any]]:
    """Per-game counts for the topic, newest first, on each side."""
    if topic == "time_management":
        from services.game_outcome import lost_on_time
        return {side: [{"game_id": g["game_id"], "chances": 1,
                        "missed": int(bool(lost_on_time(g)))} for g in rows]
                for side, rows in games.items()}
    measure = _measure(topic)
    if measure is None:
        return None
    ids = [g["game_id"] for rows in games.values() for g in rows if g.get("game_id")]
    if not ids:
        return {side: [] for side in games}
    found = {r["_id"]: r for r in await db.move_observations.aggregate(
        count_pipeline(user_id, ids, measure)).to_list(len(ids))}
    return {side: [{**found[g["game_id"]], "game_id": g["game_id"]}
                   for g in rows if g.get("game_id") in found]
            for side, rows in games.items()}


async def _coach_file(db, user_id: str) -> Optional[Dict[str, Any]]:
    from services import player_coach_file as pcf

    return await db[pcf.COLLECTION].find_one(
        {"user_id": user_id}, {"_id": 0, "behaviour_axes": 1, "progress": 1})


async def _practice(db, user_id: str, topic: str) -> Dict[str, int]:
    """Studied and practised, kept apart by how much help there was."""
    from services.personal_teaching_profile import _attempt_rows, _was_assisted

    skills = list(_LESSON_SKILLS.get(topic, (topic,)))
    attempts, lessons, learned = await asyncio.gather(
        db.training_solve_attempts.find(
            {"user_id": user_id, "pattern_type": {"$in": list(_PRACTICE_KEYS.get(topic, (topic,)))}},
            {"_id": 0, "solved": 1, "assistance": 1}).to_list(500),
        db.learning_sessions.find(
            # "shadow" rows are written from a game he played; he never saw that lesson.
            {"user_id": user_id, "rollout_mode": {"$ne": "shadow"}, "status": {"$ne": "shadow"},
             "$or": [{"skill_id": {"$in": skills}}, {"content_id": {"$in": skills}}]},
            {"_id": 0, "events.attempt": 1}).to_list(50),
        db.plan_activity.find(
            {"user_id": user_id, "action": "learn"}, {"_id": 0, "step_key": 1}).to_list(200),
    )
    out = {"studied": len(lessons), "tried": 0, "found_with_help": 0, "found_alone": 0}
    out["studied"] += sum(1 for a in learned
                          if str(a.get("step_key") or "").startswith(f"habit:gap:{topic}:"))
    for row in attempts:
        out["tried"] += 1
        if row.get("solved"):
            # A row from before help was recorded proves neither way. It
            # counts as practice and is never reported as done alone.
            out["found_alone" if row.get("assistance") == "none" else "found_with_help"] += 1
    for session in lessons:
        for attempt in _attempt_rows(session):
            out["tried"] += 1
            if attempt.get("correct"):
                out["found_with_help" if _was_assisted(attempt) else "found_alone"] += 1
    return out


# Peer comparisons in plain words. The measurement is
# services.player_behaviour_reading.better_than_peers.
_BETTER_THAN_LEVEL = {
    "Keeping pieces safe": (
        "piece_safety", "You keep your pieces safe more often than most players around your level."),
    "Answering their threats": (
        "opponent_threats", "You answer threats more often than most players around your level."),
    "Punishing their mistakes": (
        "punished", "When they slip, you make them pay more often than most players around your level."),
}


def strengths_for(topic: Optional[str], moments: Sequence[Mapping[str, Any]],
                  game_read: Optional[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    from services.objective_practice import OBJECTIVE_ALIASES

    working_on = {topic, OBJECTIVE_ALIASES.get(str(topic), topic)}
    out: List[Dict[str, Any]] = []
    for row in (game_read or {}).get("better_than_peers") or []:
        area, text = _BETTER_THAN_LEVEL.get(str(row.get("title")), (None, None))
        # Never praise the very thing the card above says to work on.
        if text and area not in working_on:
            out.append({"kind": "level", "text": text, "href": None})
    for row in moments:
        source = row.get("source") or {}
        if row.get("text"):
            out.append({"kind": "moment", "text": row["text"],
                        "href": _game_link(source.get("game_id"), source.get("move_number"))})
    return out


def other_habits(doc: Optional[Mapping[str, Any]], topic: Optional[str] = None) -> List[Dict[str, Any]]:
    """Every habit the coach file counted besides the one above, as counts.

    The file also stores "Getting better" / "Showing up more" for each. Those
    come from several tests per student at one in ten, so one of them fires by
    luck routinely; they are not repeated here.
    """
    from services.objective_practice import OBJECTIVE_ALIASES
    from services.player_coach_habit import PRACTICE_KEY

    # The same mistake is counted differently up the page (by the move there,
    # by the game here), and two numbers for one thing read as a mistake.
    shown = {topic, *(k for k, v in OBJECTIVE_ALIASES.items() if v == topic)}
    progress = (doc or {}).get("progress") or {}
    out = []
    for row in list(progress.get("habits") or []) + list(progress.get("kept") or []):
        if topic and PRACTICE_KEY.get(row.get("pattern") or row.get("kind")) in shown:
            continue
        measured = row.get("measured") or {}
        games, hit = measured.get("now_games"), measured.get("now_hit_games")
        if row.get("label") and isinstance(games, int) and isinstance(hit, int) and games:
            out.append({"label": row["label"],
                        "text": (f"In {hit} of your last {games} games." if hit
                                 else f"Not in your last {games} games.")})
    return out


# --------------------------------------------------------------------------
# sections
# --------------------------------------------------------------------------
def stage_for(games: Optional[Mapping[str, int]], has_evidence: bool) -> str:
    """"read" / "reading" / "waiting" / "no_games" / "unknown".

    Evidence wins over any games count: a student the coach has something to
    say about is never shown the empty page.
    """
    if has_evidence or (games or {}).get("read"):
        return "read"
    if games is None:
        return "unknown"
    if not games.get("imported"):
        return "no_games"
    return "reading" if games.get("being_read") else "waiting"


def working_on_section(loaded: bool, objective: Optional[Mapping[str, Any]],
                       counts: Optional[Mapping[str, Any]], games_read: Optional[int]) -> Dict[str, Any]:
    if not loaded:
        return {"status": "unavailable"}
    if not objective:
        from services.focus_bridge import _no_focus_message
        return {"status": "none", "message": _no_focus_message(games_read)["message"]}
    topic = str(objective.get("topic_key") or "")
    why = None
    if is_next_idea(objective):
        why = "It's the next idea I'd like to show you."
    elif counts:
        recent = (list(counts["since"]) + list(counts["before"]))[:WHY_GAMES]
        where = "In your last game," if len(recent) == 1 else f"In your last {len(recent)} games,"
        if any(g["missed"] for g in recent):
            why = count_sentence(topic, where, recent)
        elif any(g["missed"] for g in counts["before"]):
            why = "It cost you in your earlier games, so we keep an eye on it."
    return {
        "status": "ready",
        "topic_key": topic,
        "title": title_for(objective),
        # Word for word what Home and Learn say.
        "what_to_do": objective.get("what_to_do") or None,
        "why": why or "I picked this from your games.",
        "since": _day(_when(objective.get("since"))),
    }


def change_section(objective: Optional[Mapping[str, Any]],
                   games: Optional[Mapping[str, Sequence[Any]]],
                   counts_loaded: bool, counts: Optional[Mapping[str, Any]]) -> Optional[Dict[str, Any]]:
    """What happened in his own games since the coach started on this."""
    if not objective:
        return None

    def say(status: str, headline: str, detail: str, fact: Optional[str] = None,
            game: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        return {"status": status, "headline": headline, "detail": detail,
                "fact": fact, "game": game}

    if games is None or not counts_loaded:
        return say("unavailable", "I could not check your games just now.",
                   "Nothing is lost. Try again in a minute.")
    started = _when(objective.get("since"))
    if started is None:
        return say("not_enough", "We have only just started on this one.",
                   "I will tell you what I see in the games you play from here.")
    day, topic = _day(started), str(objective.get("topic_key") or "")
    played = len(games["since"])
    if not played:
        return say("no_games_since", "No new games to look at yet.",
                   f"We started on this on {day}. Play a few games and I will look for it in them.")
    if counts is None:
        return say("not_measured", "This one is hard to see from the board alone.",
                   f"You have played {_n(played, 'game')} since {day}. Tell me how it felt, and I will look with you.")

    rows = list(counts["since"])
    seen = len(rows)
    # The sentence names the games it counted, which can be fewer than played.
    fact = count_sentence(
        topic, f"In {'one game' if seen == 1 else f'{seen} games'} since {day},", rows)
    miss = next((g for g in rows if g["missed"]), None)
    game = ({"href": _game_link(miss["game_id"], miss.get("first_miss")),
             "label": "See the latest one"} if miss else None)
    # A coach who has read your games says what they have seen, after two
    # games or after fifty. Mohit, 2026-12-10: "An experienced coach does not
    # require hundreds of games ... to form an initial coaching impression."
    # So nothing here withholds the count, and no floor of games or chances
    # stands in front of it (there was one, 30 chances, from this morning).
    #
    # What stays gated is a CLAIM ABOUT CHANGE. "This is going wrong less
    # often" off two games is not a tentative opinion, it is a false fact, and
    # facts must be true. verdict_on_change is still the thing that decides
    # whether the games can carry that sentence; when they cannot, the coach
    # reports the count and keeps watching, which is what a coach does.
    keep = f"I will keep watching it in what you play after {day}."
    if not fact or seen != played:
        keep = f"You have played {_n(played, 'game')} since {day}. {keep}"

    if topic not in VERDICT_ALLOWED:
        return say("counted", "This is what I have seen so far.", keep, fact, game)

    status = verdict_on_change(counts["before"], rows)
    if status == "steadier":
        return say(status, "This is going wrong less often.",
                   "That is from your own games, with nobody helping you. I will keep watching.", fact, game)
    if status == "slipping":
        return say(status, "This is going wrong more often than before.",
                   "So it stays the thing we work on.", fact, game)
    if status == "no_clear_change":
        return say(status, "About the same as before.",
                   "There are enough games to see a big change, and I do not see one yet.", fact, game)
    return say("counted", "This is what I have seen so far.",
               f"{keep} Until your games tell me otherwise, it stays the thing we work on.", fact, game)


_IN_GAMES = {
    "steadier": ("shown", "It goes wrong less often now, with nobody helping."),
    "slipping": ("not_yet", "Not yet. It went wrong more often lately."),
    "no_clear_change": ("not_yet", "Not yet. About the same as before."),
    # "I cannot call it yet" and its relatives are out (Mohit, 2026-12-10):
    # each of these says what the games show and what happens next instead.
    "counted": ("unknown", "I have seen it come up, and I am still watching it."),
    "not_enough": ("unknown", "We have only just started on this one."),
    "too_close": ("unknown", "I have seen it come up, and I am still watching it."),
    "no_games_since": ("unknown", "No new games to look at yet."),
    "not_measured": ("unknown", "This one is hard to see from the board alone."),
    "unavailable": ("unknown", "I could not check this just now."),
}


def steps_section(practice: Optional[Mapping[str, int]],
                  change: Optional[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """Four different things, in four rows, so none can pass for another."""
    if not change:
        return []

    def row(key: str, label: str, done: Any, yes: str, no: str) -> Dict[str, Any]:
        return {"key": key, "label": label, "state": "done" if done else "not_yet",
                "text": yes if done else no}

    if practice is None:
        rows = [{"key": k, "label": label, "state": "unknown", "text": "I could not check this just now."}
                for k, label in (("studied", "Studied it"), ("with_help", "Practised with help"),
                                 ("alone", "Practised on your own"))]
    else:
        helped, alone, tried = practice["found_with_help"], practice["found_alone"], practice["tried"]
        tried_only = (f"You have tried {_n(tried, 'position')} so far." if tried and not alone
                      else "Not yet.")
        rows = [
            row("studied", "Studied it", practice["studied"],
                "You have opened a lesson on this.", "No lesson on this yet."),
            row("with_help", "Practised with help", helped,
                f"You found it {_n(helped, 'time')} in practice.", tried_only),
            row("alone", "Practised on your own", alone,
                f"You found it {_n(alone, 'time')} with no hint.", "Not yet."),
        ]
    state, text = _IN_GAMES[change["status"]]
    rows.append({"key": "in_games", "label": "Doing it in your own games", "state": state, "text": text})
    return rows


async def read_base(db, user_id: str) -> Dict[str, Any]:
    """Everything the coach knows before he starts to think about it.

    One read for the page and for the letter behind it (services.journey), so
    the two can never be about different objectives.
    """
    from services import player_coach_file as pcf
    from services.coaching_objective import active_objective
    from services.journey_development import development_for
    from services.objective_practice import recent_strengths

    (_, games), (objective_ok, objective), (_, moments), (_, doc) = await asyncio.gather(
        _safe("games", _games_count(db, user_id)),
        _safe("objective", active_objective(db, user_id)),
        _safe("strengths", recent_strengths(db, user_id, limit=3)),
        _safe("coach file", _coach_file(db, user_id)),
    )
    moments = moments or []
    topic = str((objective or {}).get("topic_key") or "")

    own = counts = practice = None
    counts_ok = True
    if objective:
        (_, own), (_, practice) = await asyncio.gather(
            _safe("own games", _own_games(db, user_id, _when(objective.get("since")))),
            _safe("practice", _practice(db, user_id, topic)),
        )
        if own is not None:
            counts_ok, counts = await _safe("counts", _counts(db, user_id, topic, own))

    try:
        game_read = pcf.student_read(doc)
    except Exception as exc:                                   # noqa: BLE001
        logger.warning("progress_student: level comparison unavailable (%s)", str(exc)[:160])
        game_read = None

    working_on = working_on_section(objective_ok, objective, counts, (games or {}).get("read"))
    change = None if is_next_idea(objective) else change_section(objective, own, counts_ok, counts)
    _, development = await _safe("development", development_for(
        db, user_id, objective, change=change, why=working_on.get("why")))
    return {
        "games": games, "objective_ok": objective_ok, "objective": objective, "moments": moments,
        "counts": counts, "practice": practice, "development": development, "coach_file": doc,
        "working_on": working_on, "change": change,
        "strengths": strengths_for(topic or None, moments, game_read),
    }


async def build(db, user_id: str) -> Dict[str, Any]:
    from services import journey

    base = await read_base(db, user_id)
    _, page = await _safe("journey", journey.for_page(db, user_id, base))
    page = page or dict(journey.EMPTY)
    games, objective, topic = base["games"], base["objective"], str((base["objective"] or {}).get("topic_key") or "")
    return {
        "schema_version": SCHEMA_VERSION,
        "stage": stage_for(games, bool(objective or base["moments"])),
        "games": games,
        "note": page["note"],
        "player": page["player"],
        "situations": page["situations"],
        # Until the coach has looked, what was already known stands in.
        "strengths": page["strengths"] or base["strengths"],
        "charts": page["charts"],
        "development": base["development"],
        "working_on": base["working_on"],
        "change": base["change"],
        "steps": steps_section(base["practice"], base["change"]),
        "other_habits": other_habits(base["coach_file"], topic or None),
    }
