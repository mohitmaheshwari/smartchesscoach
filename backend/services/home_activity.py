"""What the student has done lately, and how it went. For Home to notice.

No store of its own: every line is read from where that activity already keeps
its record, so Home cannot disagree with Progress about what happened.

How it went is never rounded up. The outcomes stay apart:

    alone        found it without help
    with_help    found it after a hint, or after seeing the answer
    tried        answered, and it wasn't it
    not_scored   done, with nothing to mark it by
    done         a whole thing finished that has no right answer (a game, a review)
    opened       looked at, nothing more known
    unfinished   started and left

A source that cannot be read is simply missing. Home still opens.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Mapping, Optional

from services import diagnostic_teaching as dt
from services.coaching_objective import OBJECTIVE_TITLES
from services.home_moment import ABOUT
from services.objective_practice import ASSIST_HINT, _as_datetime

logger = logging.getLogger(__name__)

ALONE, HELP, TRIED, NOT_SCORED, DONE, OPENED, UNFINISHED = (
    "alone", "with_help", "tried", "not_scored", "done", "opened", "unfinished")

# Something was actually done. The other two are intentions.
REAL = (ALONE, HELP, TRIED, NOT_SCORED, DONE)

NAMES = {**OBJECTIVE_TITLES, **ABOUT, "tactical_oversight": "Spotting what you can win",
         "calculation_depth": "Looking further ahead", "endgame_technique": "Endgames",
         "opening_knowledge": "Openings", "pawn_structure": "Pawns", "piece_activity": "Using all your pieces"}


def topic_name(topic: Optional[str]) -> Optional[str]:
    from services.diagnostic_reader import IDEAS

    key = str(topic or "")
    key = dt.idea_of_page(key) or key
    name = NAMES.get(key) or (IDEAS.get(key) or (None,))[0]
    return name[:1].lower() + name[1:] if name else None


async def _rows(coll: Any, query: Mapping[str, Any], fields: List[str], sort: str, limit: int) -> List[Dict[str, Any]]:
    try:
        return await coll.find(dict(query), {"_id": 0, **{f: 1 for f in fields}}).sort(sort, -1).limit(limit).to_list(limit)
    except Exception as exc:                                   # noqa: BLE001
        logger.warning("home: could not read what was done (%s)", type(exc).__name__)
        return []


def _event(kind: str, at: Any, outcome: str, text: str, *, key: str = "", href: Optional[str] = None,
           topic: Optional[str] = None, **extra: Any) -> Optional[Dict[str, Any]]:
    when = _as_datetime(at)
    if when is None:
        return None
    return {"kind": kind, "key": key, "at": when, "outcome": outcome, "text": text, "href": href,
            "topic": topic, **extra}


# ---------------------------------------------------------------------------
# one source each
# ---------------------------------------------------------------------------
async def _positions(db, user_id):
    """Positions from their own games, on Home or in Play with Coach."""
    rows = await _rows(db.training_solve_attempts, {"user_id": user_id, "schema_version": "objective_practice.v1"},
                       ["position_id", "objective_key", "verdict", "assistance", "attempted_at", "cause", "thought"],
                       "attempted_at", 30)
    seen, out = set(), []
    why = {}                                           # a reason they gave still stands after a second try
    for r in rows:
        if r.get("cause"):
            why.setdefault(r.get("position_id"), r["cause"])
    for r in rows:                                     # newest first: the last answer is the one that counts
        ref = r.get("position_id")
        if ref in seen:
            continue
        seen.add(ref)
        helped = r.get("assistance") == ASSIST_HINT
        verdict = r.get("verdict")
        outcome = (NOT_SCORED if verdict == "unmeasured" else
                   (HELP if helped else ALONE) if verdict in ("met", "sound_alternative") else TRIED)
        idea = dt.idea_of(ref)                         # one they missed in the diagnostic, not a game
        topic = idea or r.get("objective_key")
        name = topic_name(topic)
        what = f"a position{'' if idea else ' from your own game'}{f' about {name}' if name else ''}"
        text = {ALONE: f"You solved {what}, on your own.", HELP: f"You solved {what}, with my help.",
                TRIED: f"You worked on {what}.", NOT_SCORED: f"You tried {what}."}[outcome]
        out.append(_event("position", r.get("attempted_at"), outcome, text, key=str(ref or ""),
                          topic=topic, cause=why.get(ref) if outcome != ALONE else None))
    return out


async def _puzzles(db, user_id):
    rows = await _rows(db.puzzle_attempts, {"user_id": user_id},
                       ["puzzle_id", "at", "created_at", "correct", "topic", "drill_motif", "weakness_type"], "at", 60)
    if not rows:
        return []
    shown = {r.get("puzzle_id") for r in await _rows(db.puzzle_reveals, {"user_id": user_id},
                                                     ["puzzle_id", "created_at"], "created_at", 60)}
    groups: Dict[Any, List[Dict[str, Any]]] = {}
    for r in rows:
        when = _as_datetime(r.get("at") or r.get("created_at"))
        if when:
            topic = r.get("topic") or r.get("weakness_type") or ("missed_tactic" if r.get("drill_motif") else None)
            groups.setdefault((when.date(), topic), []).append({**r, "at": when})
    out = []
    for (_, topic), got in groups.items():
        right = [r for r in got if r.get("correct")]
        # Most puzzle pages don't record whether help was used. Solved ones are
        # only called "on your own" for nobody; seen answers are called help.
        if any(r.get("puzzle_id") in shown for r in got):
            outcome = HELP
        else:
            outcome = NOT_SCORED if right else TRIED
        name = topic_name(topic)
        text = f"You did some puzzles{f' on {name}' if name else ''}."
        out.append(_event("puzzles", max(r["at"] for r in got), outcome, text, key=str(topic or ""), topic=topic,
                          all_right=len(right) == len(got), count=len(got)))
    return out


async def _lessons(db, user_id):
    rows = await _rows(db.academy_class_sessions, {"user_id": user_id},
                       ["session_id", "kind", "class_id", "title", "passed", "started_at", "finished_at", "updated_at"],
                       "started_at", 10)
    out = []
    for r in rows:
        title = str(r.get("title") or "a lesson")
        if not r.get("finished_at"):
            out.append(_event("lesson", r.get("updated_at") or r.get("started_at"), UNFINISHED,
                              f"You started “{title}”.", key=str(r.get("class_id") or "placement")))
        elif r.get("kind") == "placement":
            out.append(_event("lesson", r["finished_at"], DONE, "You showed me what you already know.", key="placement"))
        else:
            out.append(_event("lesson", r["finished_at"], ALONE if r.get("passed") else TRIED,
                              f"You finished “{title}”.", key=str(r.get("class_id")), passed=bool(r.get("passed"))))
    return out


OUTCOME = {"win": "won", "loss": "lost", "draw": "drew"}


def played_text(game: Mapping[str, Any]) -> str:
    from services.game_outcome import user_outcome

    word = OUTCOME.get(user_outcome(game))
    colour = str(game.get("user_color") or "").capitalize()
    side = (" with me" if game.get("platform") == "coach" else "") + (f", with {colour}" if colour in ("White", "Black") else "")
    if not word:
        return f"You played a game{side}."
    return {"won": f"You won a game{side}.", "lost": f"You lost a game{side}.", "drew": f"You drew a game{side}."}[word]


async def _games(db, user_id):
    from db_filters import ACTIVE_GAMES_FILTER

    rows = await _rows(db.games, {"user_id": user_id, **ACTIVE_GAMES_FILTER},
                       ["game_id", "result", "user_color", "played_at_utc", "imported_at", "date_played", "is_analyzed", "platform"],
                       "imported_at", 8)
    out = []
    for g in rows:
        # A whole history arrives in one go at sign-up, so a game counts as
        # new by when it was played, and only then by when it arrived.
        when = next((t for t in map(_as_datetime, (g.get("played_at_utc"), g.get("date_played"), g.get("imported_at"))) if t), None)
        out.append(_event("game", when, DONE, played_text(g), key=str(g.get("game_id")),
                          href=f"/game/{g['game_id']}" if g.get("is_analyzed") and g.get("game_id") else None,
                          read=bool(g.get("is_analyzed")), platform=g.get("platform")))
    return out


async def _coach_games(db, user_id):
    rows = await _rows(db.coach_sessions, {"user_id": user_id, "status": "active"},
                       ["session_id", "status", "created_at", "last_move_at", "move_history", "game_mode"], "created_at", 3)
    out = []
    for s in rows:
        if len(s.get("move_history") or []) < 2:
            continue                                   # opened and never really started
        out.append(_event("coach_game", s.get("last_move_at") or s.get("created_at"), UNFINISHED,
                          "You have a game with me still going.", key=str(s.get("session_id")),
                          href=f"/play-with-coach?session={s.get('session_id')}"))
    return out


async def _talks(db, user_id):
    """Going through a game together."""
    rows = await _rows(db.reflection_sessions, {"user_id": user_id, "reflection_kind": "coaching_conversation"},
                       ["game_id", "created_at", "coaching.student_said", "coaching.student_option", "coaching.student_moves"],
                       "created_at", 20)
    by_game: Dict[Any, List[Dict[str, Any]]] = {}
    for r in rows:
        by_game.setdefault(r.get("game_id"), []).append(r)
    out = []
    for game_id, turns in by_game.items():
        said = any((t.get("coaching") or {}).get(k) for t in turns
                   for k in ("student_said", "student_option", "student_moves"))
        out.append(_event("review", turns[0].get("created_at"), DONE if said else OPENED,
                          "You went through a game with me." if said else "You opened a game to go through.",
                          key=str(game_id or ""), href=f"/game/{game_id}" if game_id else None))
    return out


async def _watched(db, user_id):
    rows = await _rows(db.watch_answers, {"user_id": user_id}, ["game_id", "tier", "at"], "at", 20)
    if not rows:
        return []
    good = any(str(r.get("tier") or "") in ("best", "good", "same") for r in rows[:5])
    return [_event("watch", rows[0].get("at"), NOT_SCORED, "You watched a game and guessed the moves.",
                   key=str(rows[0].get("game_id") or ""), href="/watch", went_well=good)]


async def _openings(db, user_id):
    from services.opening_learning import last_activity

    rows = await _rows(db.user_opening_mastery, {"user_id": user_id},
                       ["opening_key", "last_viewed", "last_practice_evidence"], "last_viewed", 100)
    last = last_activity(rows)
    if not last:
        return []
    outcome = {"studied": OPENED, "practised_alone": ALONE, "practised_with_help": HELP}[last["kind"]]
    text = {OPENED: "You looked at an opening.", ALONE: "You practised an opening on your own.",
            HELP: "You practised an opening with my help."}[outcome]
    return [_event("opening", last["when"], outcome, text, key=str(last.get("lesson_key") or ""),
                   href=f"/openings/{last['lesson_key']}" if last.get("lesson_key") else None)]


async def _calculation(db, user_id):
    rows = await _rows(db.calculation_test_attempts, {"user_id": user_id}, ["found_the_idea", "created_at"], "created_at", 3)
    if not rows:
        return []
    return [_event("calculation", rows[0].get("created_at"), ALONE if rows[0].get("found_the_idea") else TRIED,
                   "You worked out a position in your head.", href="/calculation-test")]


async def _asked(db, user_id, state):
    """The chat keeps no transcript. What is known is when it was last used."""
    at = ((state or {}).get("chat") or {}).get("at")
    return [_event("chat", at, DONE, "You asked me something.")] if at else []


async def recent(db, user_id: str, state: Optional[Mapping[str, Any]] = None) -> List[Dict[str, Any]]:
    """Everything above, newest first."""
    got = await asyncio.gather(
        _positions(db, user_id), _puzzles(db, user_id), _lessons(db, user_id), _games(db, user_id),
        _coach_games(db, user_id), _talks(db, user_id), _watched(db, user_id), _openings(db, user_id),
        _calculation(db, user_id), _asked(db, user_id, state), return_exceptions=True)
    out: List[Dict[str, Any]] = []
    for part in got:
        if isinstance(part, BaseException):
            logger.warning("home: one kind of activity is unavailable (%s)", type(part).__name__)
            continue
        out += [e for e in part if e]
    now = datetime.now(timezone.utc)
    return sorted((e for e in out if e["at"] <= now), key=lambda e: e["at"], reverse=True)
