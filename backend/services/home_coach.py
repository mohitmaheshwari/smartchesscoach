"""The coach on Home: one thing to do now, and why. GET /api/home/coach.

    the student       services/coaching_objective.py (the same focus Progress reads)
    what happened     services/home_activity.py
    what could be next services/home_options.py (only things that work)
    the board         services/home_moment.py, services/home_lesson.py

The page never waits for the AI. Plain rules choose at once; when something has
changed, the AI looks at the same list behind the page and may choose another
item from it and say why. Anything it picks or writes that fails a check is
thrown away, and the plain choice stands.

Kept on the user's own record, `users.home_coach`: what was recommended, what
was opened, the position being taught. Nothing here is a second record of the
student; delete the account and it goes too.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import re
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Awaitable, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from services import home_activity as ha
from services import diagnostic_teaching, home_lesson, home_moment
from services import home_options as hop
from services.objective_practice import _as_datetime

logger = logging.getLogger(__name__)

VERSION = "home_coach.v1"
FIELD = "home_coach"
MODEL = os.environ.get("COACHING_CONVERSATION_MODEL", "gpt-6-luna")
EFFORT = os.environ.get("HOME_COACH_EFFORT", "low")
# The first release chooses by the plain rules. Tried twice on made-up students
# (scripts/home_ai_trial.py): of the last 11 the AI agreed with the rules on 9,
# had one answer rejected, and its wording was no better. Turn on to try again.
USE_AI = False
VISIT_GAP = timedelta(minutes=30)        # away this long and it's a new visit
LONG_AWAY = timedelta(days=7)
RECENT_GAME = timedelta(days=30)
TRY_AGAIN_S = 3600.0
BEGINNER_LEVELS = ("learning_moves", "know_rules")

LLM = Callable[..., Awaitable[str]]
_running: Dict[str, "asyncio.Task[Any]"] = {}
_tried: Dict[str, Any] = {}


def _now() -> datetime:
    return datetime.now(timezone.utc)


async def _safe(work: Awaitable[Any], default: Any, what: str) -> Any:
    try:
        return await work
    except Exception as exc:                                   # noqa: BLE001
        logger.warning("home: %s unavailable (%s: %s)", what, type(exc).__name__, str(exc)[:120])
        return default


# ---------------------------------------------------------------------------
# what is kept
# ---------------------------------------------------------------------------
_USER = {"_id": 0, "user_id": 1, "name": 1, "self_assessed_level": 1, "chess_com_username": 1, "lichess_username": 1,
         FIELD: 1}


async def _user(db, user_id: str) -> Dict[str, Any]:
    return await db.users.find_one({"user_id": user_id}, _USER) or {"user_id": user_id}


async def _save(db, user_id: str, fields: Mapping[str, Any]) -> None:
    await db.users.update_one({"user_id": user_id}, {"$set": {f"{FIELD}.{k}": v for k, v in fields.items()}})


# ---------------------------------------------------------------------------
# where the student is
# ---------------------------------------------------------------------------
async def _stage(db, user: Mapping[str, Any]) -> str:
    from db_filters import ACTIVE_GAMES_FILTER

    mine = {"user_id": user["user_id"], **ACTIVE_GAMES_FILTER}
    if await db.games.find_one({**mine, "is_analyzed": True}, {"_id": 0, "game_id": 1}):
        return "ready"
    if await db.games.find_one(mine, {"_id": 0, "game_id": 1}):
        return "reading"
    linked = user.get("chess_com_username") or user.get("lichess_username")
    level = user.get("self_assessed_level")
    if level in BEGINNER_LEVELS or (not level and not linked):
        return "beginner"
    return "no_games"


def _first_name(user: Mapping[str, Any]) -> str:
    name = str(user.get("name") or "").strip().split(" ")[0]
    return name if name and "@" not in name and len(name) <= 20 else ""


def greeting(stage: str, user: Mapping[str, Any], events: Sequence[Mapping[str, Any]],
             last_seen: Optional[datetime], now: datetime) -> str:
    name = _first_name(user)
    who = f", {name}" if name else ""
    if stage == "reading":
        return f"I have your games{who}. I'm reading them now."
    last = hop.last_done(events, now)
    if last and now - last["at"] < VISIT_GAP:
        text = {("position", ha.ALONE): "You found that one on your own",
                ("position", ha.HELP): "You found that one with a hint",
                ("position", ha.TRIED): "Good try on that one",
                ("lesson", ha.ALONE): "That's another lesson done",
                ("lesson", ha.TRIED): "Good effort on that lesson",
                ("lesson", ha.DONE): "Thanks, now I know where to start",
                ("puzzles", ha.NOT_SCORED): "Nice work on those puzzles",
                ("puzzles", ha.HELP): "Nice work on those puzzles",
                ("review", ha.DONE): "Good talk about that game",
                ("opening", ha.ALONE): "You know that opening move now",
                ("watch", ha.NOT_SCORED): "I liked watching that game with you"}.get((last["kind"], last["outcome"]))
        if text:
            return f"{text}{who}."
    lesson = next((e for e in events if e["kind"] == "lesson" and e.get("passed")), None)
    if stage == "beginner" and lesson and now - lesson["at"] > VISIT_GAP:
        title = re.sub(r"^.*“(.+)”.*$", r"\1", lesson["text"])
        return f"Last time we did “{title}”{who}. Let's build on that."
    if last_seen is None and stage in ("beginner", "no_games"):
        return f"Welcome{who}. I'm your coach."
    read = _read_since(events, last_seen) if stage == "ready" else ""
    if last_seen and now - last_seen > LONG_AWAY:
        return f"It's good to have you back{who}.{read}"
    return f"Good to see you{who}.{read}"


def _read_since(events: Sequence[Mapping[str, Any]], since: Optional[datetime]) -> str:
    """Which of their newest games I've read since they were last here."""
    n = 0
    for e in events:
        if e["kind"] != "game":
            continue
        if not e.get("read") or (since and e["at"] <= since):
            break
        n += 1
    if not n:
        return ""
    if n == 1:
        return " I've read your last game."
    many = {2: "last two", 3: "last three", 4: "last four", 5: "last five"}.get(n, "latest")
    return f" I've read your {many} games."


def news(events: Sequence[Mapping[str, Any]], since: Optional[datetime],
         applied: Optional[Mapping[str, Any]] = None) -> List[Dict[str, Any]]:
    """What happened since the last visit. Nothing on a first visit."""
    if not since:
        return []
    out: List[Dict[str, Any]] = []
    kinds = set()
    for e in events:
        if e["at"] <= since or e["kind"] in ("chat", "coach_game") or e["outcome"] in (ha.OPENED, ha.UNFINISHED):
            continue
        if e["kind"] in kinds:                       # the newest of each kind says enough
            continue
        kinds.add(e["kind"])
        out.append({"text": e["text"], "href": e["href"]})
        if applied and e["kind"] == "game" and e["key"] == applied["game_id"]:
            out.append({"text": applied["text"], "href": applied["href"]})
    return out[:3]


def personal_line(events: Sequence[Mapping[str, Any]], applied: Optional[Mapping[str, Any]],
                  now: datetime) -> Optional[Dict[str, Any]]:
    """One true thing about them, for when nothing else on the page is: what
    we're working on going well in their last game, or how that game ended."""
    if applied and applied["went_well"]:
        return {"kind": "good", "text": applied["text"], "href": applied["href"]}
    last = next((e for e in events if e["kind"] == "game"), None)
    if not last or now - last["at"] > RECENT_GAME:
        return None
    text = last["text"].replace(" a game", " your last game", 1)
    if text.startswith("You lost"):
        together = " I've read it, so we can look at it together." if last.get("read") else ""
        return {"kind": "habit", "text": text + together, "href": last["href"]}
    if text.startswith(("You won", "You drew")):
        return {"kind": "good", "text": text, "href": last["href"]}
    return None


MORE = {
    "understand": {"key": "understand", "label": "Understand my chess", "href": "/progress"},
    "teach": {"key": "teach", "label": "Teach me something", "href": "/learn"},
    "challenge": {"key": "challenge", "label": "Challenge me", "href": "/training"},
    "play": {"key": "challenge", "label": "Play a game", "href": "/play-with-coach"},
    "connect": {"key": "connect", "label": "Connect your games", "href": "/import"},
    "talk": {"key": "talk", "label": "Talk to my coach", "href": None},
}


def more(stage: str) -> List[Dict[str, Any]]:
    keys = {"beginner": ("play", "talk", "connect"), "no_games": ("connect", "teach", "talk"),
            "reading": ("teach", "challenge", "talk")}.get(stage, ("understand", "teach", "challenge", "talk"))
    return [dict(MORE[k]) for k in keys]


def _page_topic(topic: Any) -> str:
    """The name the practice pages know this by."""
    from services.objective_practice import practice_objective_for

    objective = practice_objective_for(topic)
    key = objective.topic_key if objective else str(topic or "")
    return {home_moment.THREATS: "king_safety"}.get(key, key)


def _in_games(focus: Optional[Mapping[str, Any]]) -> Optional[str]:
    """The focus, as something that can be recognised in a game. A pin can't be:
    "missed a tactic" is not the same as "missed a pin"."""
    topic, idea = (focus or {}).get("topic_key"), (focus or {}).get("idea")
    if idea:
        return topic if idea in ("piece_safety", "threat_response", "tactics") else None
    return topic


def _want(focus: Optional[Mapping[str, Any]]) -> str:
    """What a position on Home should be about."""
    idea = (focus or {}).get("idea")
    return f"{diagnostic_teaching.PREFIX}{idea}" if idea else str((focus or {}).get("topic_key") or "")


def _teachable(focus: Mapping[str, Any], moment: Optional[Mapping[str, Any]]) -> bool:
    """Is there anything here that teaches what we'd be naming?"""
    return bool(focus.get("link") or moment or focus.get("topic_key") == "time_management")


async def _focus(db, user_id: str) -> Optional[Dict[str, Any]]:
    from services.area_practice_links import practice_link
    from services.coaching_objective import active_objective

    got = await active_objective(db, user_id)
    if not got or not got.get("what_to_do"):
        return None
    idea = got.get("idea")                       # only when the diagnostic chose it, and then it knows the way
    link = got.get("link") if idea else await _safe(practice_link(db, user_id, _page_topic(got.get("topic_key"))), None,
                                                    "practice link")
    since = _as_datetime(got.get("since"))
    return {"topic_key": got.get("topic_key"), "idea": idea, "title": got.get("title") or "What we're working on",
            "what_to_do": got["what_to_do"],
            "why": ("It comes from the positions you tried." if got.get("chosen_from") == "diagnostic" else
                    "It comes from what I saw in your games." if got.get("from_game_read") else None),
            "since": f"{since.day} {since:%B}" if since else None,
            "href": (link or {}).get("href"), "link": link}


async def _link_for(db, user_id: str, found: Optional[Mapping[str, Any]]) -> Optional[Dict[str, str]]:
    """Somewhere to try again what the diagnostic wasn't sure about, checked not to be empty."""
    if not found or found.get("kind") != "ask_again":
        return None
    return await diagnostic_teaching.link_for(db, user_id, str(found.get("idea") or ""), found.get("practice_href"))


# The thing we're working on, met in a real game: (it went wrong, it went right).
_MET_IN_A_GAME = {
    "piece_safety": ({"destination_safety_exact.fires": True}, {"destination_safety_exact.outcome": "handled"}),
    "king_safety": ({"ignored_opponent_threat": True}, {"responded_to_threat": True}),
    "missed_tactic": ({"$or": [{"tactic_opportunity.free_material.coachable": True},
                               {"tactic_opportunity.mate_in_one.coachable": True}]}, {"punished_opponent_blunder": True}),
}


async def _applied(db, user_id: str, topic: Optional[str], game_id: Optional[str]) -> Optional[Dict[str, Any]]:
    """Did what we're working on come up in this game? None when it didn't,
    which is not the same as getting it right."""
    if not game_id or topic not in _MET_IN_A_GAME:
        return None
    wrong, right = _MET_IN_A_GAME[topic]
    for query, text in ((wrong, "What we're working on came up in your last game, and it got away."),
                        (right, "What we're working on came up in your last game, and you got it right.")):
        row = await db.move_observations.find_one({"user_id": user_id, "game_id": game_id, **query},
                                                  {"_id": 0, "move_number": 1})
        if row:
            move = row.get("move_number")
            return {"game_id": game_id, "text": text, "went_well": query is right,
                    "href": f"/game/{game_id}?move={move}" if move else f"/game/{game_id}"}
    return None


async def _clock(db, user_id: str) -> Optional[Dict[str, Any]]:
    """Which clock loses their games, from the clocks themselves. Home's own saved line."""
    from services.player_coach_file import home_lines

    lines = await asyncio.wait_for(home_lines(db, user_id), 3)
    advice = (lines or {}).get("clock_advice")
    return advice if advice and advice.get("headline") else None


async def _noticed(db, user_id: str) -> List[Dict[str, Any]]:
    from services.objective_practice import recent_strengths

    out = []
    for s in await recent_strengths(db, user_id, limit=1):
        src = s.get("source") or {}
        href = f"/game/{src['game_id']}?move={src['move_number']}" if src.get("game_id") and src.get("move_number") else None
        # The line was written for a page about that game. Here it stands alone.
        text = s["text"].replace("In that game you", "In one of your games you", 1)
        out.append({"kind": "good", "text": text, "href": href})
    return out


# ---------------------------------------------------------------------------
# the position being taught
# ---------------------------------------------------------------------------
async def _moment(db, user_id: str, state: Mapping[str, Any], focus: Optional[Mapping[str, Any]],
                  newest: Optional[str], may_write: bool) -> Optional[Dict[str, Any]]:
    """The kept one while it lasts, else a new one. The engine is only asked
    when there is something new to look for."""
    kept = state.get("moment")
    want = _want(focus)
    if home_moment.still_good(kept) and (kept.get("tries") or kept.get("for", want) == want):
        return dict(kept)
    key = f"{want}|{newest}|{(kept or {}).get('finished_at')}"
    none = state.get("no_moment") or {}
    at = _as_datetime(none.get("at"))
    if none.get("key") == key and at and _now() - at < home_moment.LOOK_AGAIN:
        return None
    got = await _safe(home_moment.choose(db, user_id, (focus or {}).get("topic_key"), (focus or {}).get("idea")), None, "a position to teach")
    if got:
        got["for"] = want
    if may_write:
        if got:
            await _save(db, user_id, {"moment": got})
        else:
            await _save(db, user_id, {"no_moment": {"key": key, "at": _now().isoformat()}})
    return got


# ---------------------------------------------------------------------------
# reading everything
# ---------------------------------------------------------------------------
async def _options(stage: str, *, lesson, moment, on_focus=True, events, focus, learning, seen=None, link_seen=None, applied=None,
                   clock=None) -> List[Dict[str, Any]]:
    topic, link = (focus or {}).get("topic_key"), (focus or {}).get("link")

    def about(option):
        return {**option, "about": True} if option and focus else option

    def first(option):
        return {**option, "first": True} if option else None

    taught, position = about(hop.taught_option(focus)), hop.position_option(moment, topic)
    # A position started earlier, on something else, may still be finished.
    position = about(position) if on_focus else first(position)
    out: List[Optional[Dict[str, Any]]] = [first(hop.resume_option(events)), taught]
    if stage in ("beginner", "no_games"):
        # Someone who already plays isn't sent to the rook; the lessons are in "Teach me something".
        out.append(hop.lesson_option(lesson) if stage == "beginner" else None)
        out += [hop.diagnostic_option(seen or {}, link_seen, stage), position]
        out += [hop.play_option("no_games"), dict(hop.CONNECT) if stage == "no_games" else None]
    else:
        if lesson and lesson["state"] != "all_done":
            out.append({**hop.lesson_option(lesson), "rank": 90 if lesson.get("begun") else 63, "first": bool(lesson.get("begun"))})
        out += [hop.diagnostic_option(seen or {}, link_seen, stage), position,
                about(hop.practice_option(topic, link)) if focus and not focus.get("idea") else None]
        if stage == "ready":
            review, time = hop.game_option(events, applied), hop.clock_option(topic, clock)
            out += [first(review) if review and review["rank"] >= hop.FRESH else review,
                    about(time) if topic == "time_management" else time, dict(hop.COUNT)]
        out += [hop.opening_option(learning), hop.play_option(stage), dict(hop.WATCH)]
    return [o for o in out if o]


def _key(options: Sequence[Mapping[str, Any]], events: Sequence[Mapping[str, Any]],
         focus: Optional[Mapping[str, Any]], opened: Optional[Mapping[str, Any]]) -> str:
    """Changes when the student has done something, or could do something new."""
    last = [(e["kind"], e["key"], e["outcome"], e.get("cause"), e["at"].isoformat()) for e in events[:4]]
    return hashlib.sha256(json.dumps([VERSION, sorted(o["id"] for o in options), last, (focus or {}).get("topic_key"),
                                      (opened or {}).get("id"), int((opened or {}).get("count") or 0) >= hop.LEFT_TWICE],
                                     default=str).encode()).hexdigest()[:16]


def _same(choice: Mapping[str, Any], before: Optional[Mapping[str, Any]]) -> bool:
    """The same thing recommended again, after something was done in between."""
    if not before or not before.get("kind"):
        return False
    return (before["kind"], before.get("choice_key") if before["kind"] != "position" else "") == (
        choice["kind"], choice["key"] if choice["kind"] != "position" else "")


def _left_it(choice: Mapping[str, Any], opened: Optional[Mapping[str, Any]], now: datetime) -> bool:
    at = _as_datetime((opened or {}).get("at"))
    return bool(opened and opened.get("id") == choice["id"] and at and now - at > timedelta(minutes=2))


def still_open(opened: Optional[Mapping[str, Any]], events: Sequence[Mapping[str, Any]]) -> Optional[Mapping[str, Any]]:
    """What the student opened and has done nothing since."""
    at = _as_datetime((opened or {}).get("at"))
    if not at or any(e["at"] > at and e["outcome"] in ha.REAL and e["kind"] != "chat" for e in events):
        return None
    return opened


async def for_page(db, user_id: str, *, may_write: bool = True) -> Dict[str, Any]:
    """The whole of Home. Never waits for the AI."""
    now = _now()
    user = await _user(db, user_id)
    user["user_id"] = user_id
    state = user.get(FIELD) or {}
    stage = await _stage(db, user)
    events, focus, learning = await asyncio.gather(
        _safe(ha.recent(db, user_id, state), [], "recent activity"),
        _safe(_focus(db, user_id), None, "the focus") if stage != "beginner" else _nothing(),
        _safe(_learning(db, user_id), None, "openings"))
    lesson = moment = None
    noticed: List[Dict[str, Any]] = []
    if stage == "beginner":
        lesson = await _safe(home_lesson.lesson_state(db, user), None, "the lesson")
        if lesson and lesson["state"] == "all_done":
            stage, lesson = "no_games", None
    elif stage == "ready":
        if user.get("self_assessed_level") in BEGINNER_LEVELS or any(e["kind"] == "lesson" for e in events):
            lesson = await _safe(home_lesson.lesson_state(db, user), None, "the lesson")
        newest = next((e["key"] for e in events if e["kind"] == "game"), None)
        moment, noticed = await asyncio.gather(
            _safe(_moment(db, user_id, state, focus, newest, may_write), None, "a position to teach"),
            _safe(_noticed(db, user_id), [], "good moves"))
    if stage not in ("beginner", "ready") and ((focus or {}).get("idea") or (state.get("moment") or {}).get("tries")):
        moment = await _safe(_moment(db, user_id, state, focus, None, may_write), None, "a position to teach")
    on_focus = not moment or moment.get("for") == _want(focus)
    if moment and moment.get("tries") and not on_focus:
        focus = None                               # halfway through something else: finish that first
    if focus and not _teachable(focus, moment if on_focus else None):
        logger.info("home: nothing can teach %s to %s today, so it isn't named", focus.get("topic_key"), user_id)
        focus = None

    if moment and moment.get("tries"):
        # Halfway through this one: it isn't something they've done yet.
        events = [e for e in events if not (e["kind"] == "position" and e["key"] == moment["situation"]["position_id"])]
    seen: Dict[str, Any] = await home_lesson.diagnostic(db, user_id) if stage != "beginner" else {}
    link_seen = await _safe(_link_for(db, user_id, seen.get("next")), None, "practice") if seen.get("leads") else None
    applied = clock = None
    if stage == "ready":
        read = next((e for e in events if e["kind"] == "game" and e.get("read")), None)
        applied, clock = await asyncio.gather(
            _safe(_applied(db, user_id, _in_games(focus), (read or {}).get("key")), None, "the last game"),
            _safe(_clock(db, user_id), None, "the clock"))
        if clock and len(noticed) < 2:
            noticed = noticed + [{"kind": "habit", "text": f"{clock['headline']} {clock['detail']}", "href": None}]
    opened = still_open(state.get("opened"), events)
    options = hop.rank(await _options(stage, lesson=lesson, moment=moment, on_focus=on_focus, events=events, focus=focus, learning=learning,
                                      seen=seen, link_seen=link_seen, applied=applied, clock=clock),
                       events, opened=opened, now=now)
    plain = options[0]
    key = _key(options, events, focus, opened)

    # --- the AI's pick, when it has looked at exactly this ---
    saved = (state.get("ai") or {}) if USE_AI else {}
    mine = next((o for o in fair_choices(options, events, now) if o["id"] == saved.get("id")), None) if saved.get("key") == key else None
    choice = dict(mine or plain)
    decided_by = "coach" if mine else "plain"
    if mine:
        choice["why"] = saved.get("why") or choice["why"]
    seen, prev = _as_datetime(state.get("seen_at")), _as_datetime(state.get("prev_seen_at"))
    new_visit = seen is None or now - seen > VISIT_GAP
    last_visit = seen if new_visit else prev

    before = state.get("last") or {}
    changed = before.get("key") != key
    was = before if changed else state.get("before_last")
    same = _same(choice, was)
    if _left_it(choice, opened, now) and not mine and choice["kind"] != "lesson":
        choice["why"] = f"You opened this one earlier. {choice['why']}"
        same = True
    elif same and not mine and not hop.last_done(events, now):
        choice["why"] = f"Still this one. {choice['why']}"

    updating = False
    if USE_AI and may_write and not mine and len(options) > 1 and stage == "ready":
        updating = _start(db, user_id, key, _brief(options, events, focus, was, opened, now))
    if may_write:
        keep: Dict[str, Any] = {"seen_at": now.isoformat()}
        if state.get("opened") and not opened:
            keep["opened"] = None
        if new_visit and seen:
            keep["prev_seen_at"] = seen.isoformat()
        if changed:
            keep["before_last"] = {k: before.get(k) for k in ("id", "kind", "choice_key")} if before else None
        if changed or before.get("id") != choice["id"]:
            # `key` is the evidence it was chosen on; `choice_key` is the option's own.
            keep["last"] = {"id": choice["id"], "kind": choice["kind"], "key": key, "choice_key": choice["key"],
                            "at": now.isoformat()}
        await _safe(_save(db, user_id, keep), None, "keeping the visit")

    lately = news(events, last_visit, applied)
    if stage == "ready" and not lately and not any(n["kind"] == "good" for n in noticed):
        told = applied if applied and applied["text"] not in choice["why"] else None
        line = personal_line(events, told, now)
        if line:
            noticed = sorted([line] + noticed, key=lambda n: n["kind"] != "good")

    teach = None
    if choice["where"] == "here" and choice["kind"] == "lesson" and lesson:
        teach = {"type": "lesson", "title": lesson["view"]["title"], "session": lesson["view"]}
    elif choice["where"] == "here" and choice["kind"] == "position" and moment:
        teach = home_moment.view(moment)
    return {
        "schema_version": VERSION, "stage": stage,
        "greeting": (saved.get("greeting") if mine else None) or greeting(stage, user, events, last_visit, now),
        "news": lately,
        "do_next": {**{k: choice[k] for k in ("id", "kind", "title", "why", "button", "where", "href")},
                    "same_as_before": same},
        "teach": teach,
        "focus": {k: focus[k] for k in ("title", "what_to_do", "why", "since", "href")} if focus else None,
        "noticed": noticed[:2], "more": more(stage), "updating": updating, "decided_by": decided_by,
    }


async def _nothing():
    return None


async def _learning(db, user_id: str):
    from services.opening_learning import opening_learning

    if not await db.user_opening_mastery.find_one({"user_id": user_id}, {"_id": 0, "opening_key": 1}):
        return None
    return await opening_learning(db, user_id)


# ---------------------------------------------------------------------------
# what the page tells us
# ---------------------------------------------------------------------------
async def opened(db, user_id: str, option_id: str) -> None:
    state = (await _user(db, user_id)).get(FIELD) or {}
    last = state.get("last") or {}
    if not option_id or last.get("id") != option_id:
        return                                         # not what was recommended
    was = state.get("opened") or {}
    count = int(was.get("count") or 0) + 1 if was.get("id") == option_id else 1
    await _save(db, user_id, {"opened": {"id": option_id, "at": _now().isoformat(), "count": count}})


async def note_chat(db, user_id: str) -> None:
    """The student asked the coach something. When, and nothing else."""
    await _safe(_save(db, user_id, {"chat": {"at": _now().isoformat()}}), None, "noting the chat")


async def answer_position(db, user_id: str, payload: Mapping[str, Any]) -> Dict[str, Any]:
    state = (await _user(db, user_id)).get(FIELD) or {}
    moment = state.get("moment") or {}
    if not moment.get("situation") or moment["situation"].get("position_id") != payload.get("position_id"):
        raise home_moment.CannotAnswer("That position has moved on.")
    moment["user_id"] = user_id
    out, row, facts = await asyncio.to_thread(
        home_moment.play, moment, str(payload.get("step") or ""), move=payload.get("move"), choice=payload.get("choice"))
    if row:
        await db.training_solve_attempts.insert_one(dict(row))
    if facts and moment.get("last_attempt"):
        await db.training_solve_attempts.update_one(
            {"user_id": user_id, "attempt_id": moment["last_attempt"]}, {"$set": facts})
    fields: Dict[str, Any] = {"moment": moment}
    if out["finished"]:
        fields["opened"] = None                        # finished, so not left halfway
    await _save(db, user_id, fields)
    return out


async def position_hint(db, user_id: str, position_id: str) -> str:
    state = (await _user(db, user_id)).get(FIELD) or {}
    moment = state.get("moment") or {}
    if not moment.get("situation") or moment["situation"].get("position_id") != position_id:
        raise home_moment.CannotAnswer("That position has moved on.")
    await _save(db, user_id, {"moment.hint": True})
    return home_moment.hint(moment["situation"])


# ---------------------------------------------------------------------------
# the AI, behind the page
# ---------------------------------------------------------------------------
SYSTEM = """You are a chess coach. This student has just opened the app. Tell them the ONE thing to do now, and why.

You are given:
- "just happened": the last thing the student did, and what it showed. Start from this.
- "usual choice": what we would normally do next, with the reason. It is a good choice. Keep it unless the student's own evidence points somewhere better.
- "other choices": the only other things you may pick.
- "evidence": what the student did, each with an id.
- "working on": the subject. Background only. It is never a reason by itself.

Rules:
- "id": the usual choice, or one of the other choices, copied exactly.
- "because": the id of the evidence your choice rests on. Required if you pick another choice. Use null if you keep the usual choice.
- "why": one or two short sentences to the student, under 30 words, in simple English a twelve-year-old understands. Say what they just did, then what comes next and what they'll get from it. If they succeeded, say that first, in plain words. If they had help, say so kindly. If nothing just happened, give the reason for the choice.
- "greeting": one short sentence, under 12 words, about them, not about you. No name.
- Say only what you were told. You haven't seen the board: don't talk about a position, a move, a square, a piece, a danger or a threat, unless the words are in what you were given.
- No numbers, ratings or percentages. No exclamation marks.
- Never say why a mistake happened unless "they told you" says so. One wrong answer is one wrong answer, never a habit. Never say they mastered, fixed or always do anything.

Answer with JSON only: {"id": "...", "because": null, "why": "...", "greeting": "..."}"""

_OUTCOME_WORDS = {ha.ALONE: "did it alone", ha.HELP: "did it with help", ha.TRIED: "tried, didn't get it",
                  ha.NOT_SCORED: "did it, not marked", ha.DONE: "finished it", ha.OPENED: "only opened it",
                  ha.UNFINISHED: "started, didn't finish"}
_CAUSE_WORDS = {"not_seen": "they didn't see it", "miscounted": "they saw it but worked it out wrong",
                "misjudged": "they saw it and preferred something else", "doubted": "they saw it but didn't trust it", "unknown": "they weren't sure why"}


def _ago(at: datetime, now: datetime) -> str:
    h = (now - at).total_seconds() / 3600
    return "just now" if h < 1 else "today" if h < 18 else "in the last few days" if h < 96 else "a while ago"


def fair_choices(options: Sequence[Mapping[str, Any]], events: Sequence[Mapping[str, Any]],
                 now: datetime) -> List[Mapping[str, Any]]:
    """What the AI may choose from: the plain choice first, then the others that
    still make sense after what the student just did."""
    usual, last = options[0], hop.last_done(events, now)
    out = [usual]
    for o in options[1:]:
        if usual["kind"] in ("rest", "lesson") or o["rank"] < usual["rank"] - 35:
            continue
        if usual.get("about") and not hop.fits(o):
            continue                                   # we've just named what we're working on
        drill = o["kind"] == "position" or (o["kind"] == "practice" and o["key"] != "calculation")
        if last and drill and last["kind"] in ("position", "puzzles") and (
                last["outcome"] == ha.ALONE or last.get("all_right")):
            continue                                   # they've shown it: not the same again
        if last and last["kind"] == "game" and o["id"] == "play:new":
            continue
        if last and last["kind"] == o["kind"] and o["kind"] in ("review", "watch", "opening"):
            continue
        out.append(o)
    return out[:4]


def _success(last: Optional[Mapping[str, Any]]) -> Optional[str]:
    """alone, help or won, when the last thing they did went well."""
    if not last:
        return None
    if last["kind"] == "game":
        return "won" if last["text"].startswith("You won") else None
    return {ha.ALONE: "alone", ha.HELP: "help"}.get(last["outcome"])


def _brief(options, events, focus, was, opened, now) -> Dict[str, Any]:
    """All the AI is told. Keys that start with _ are for the checks, not for it."""
    choices = fair_choices(options, events, now)
    recent = [e for e in events[:6] if now - e["at"] < timedelta(days=14)]
    last = hop.last_done(events, now)

    def told(e):
        out = {"what": e["text"], "how it went": _OUTCOME_WORDS[e["outcome"]], "when": _ago(e["at"], now)}
        if e.get("cause") in _CAUSE_WORDS:
            out["they told you" if e["cause"] != "not_seen" else "what it showed"] = _CAUSE_WORDS[e["cause"]]
        return out

    return {
        "just happened": told(last) if last else "Nothing yet today.",
        "usual choice": {"id": choices[0]["id"], "what": choices[0]["title"], "reason": choices[0]["why"]},
        "other choices": [{"id": o["id"], "what": o["title"], "reason": o["why"]} for o in choices[1:]],
        "evidence": [{"id": f"e{n}", **told(e)} for n, e in enumerate(recent, 1)],
        "working on": (focus or {}).get("title"),
        "you last suggested": (was or {}).get("id"),
        "they opened it and left": bool(opened and was and opened.get("id") == was.get("id")),
        "_success": _success(last),
    }


_NOT_ALLOWED = re.compile(
    r"\d|%|checkmat|\bmate\b|\b(?:fork|pin|skewer|stockfish|engine|centipawn|rating|elo|"
    r"always|never|every time|mastered|fixed|cured|habit|weakness|because you (?:were|are|feel|felt)|impatien|careless|"
    r"nervous|afraid|lazy|tilt|rush|panic|confiden|blunder|talent|detector|data|algorithm|AI)\b", re.I)
_PIECES = re.compile(r"\b(?:king|queen|rook|bishop|knight|pawn|castl)", re.I)
# Things about a board or a game it wasn't shown, unless it was told in those words.
_UNSEEN = re.compile(r"\b(?:danger|threat\w*|this position|that position|(?:in|from) (?:your|the|that|this) (?:last )?game|"
                     r"lost a piece|won a piece|attack\w*|defen[cd]\w*)\b", re.I)
_SAYS_SO = {
    "alone": re.compile(r"\b(?:on your own|by yourself|yourself|alone|without (?:any )?help|no help)\b", re.I),
    "help": re.compile(r"\b(?:help|hint|together|with me|showed you|pointed)\b", re.I),
    "won": re.compile(r"\b(?:won|win|winning|victory)\b", re.I),
}


def check(got: Any, brief: Mapping[str, Any]) -> Tuple[Optional[Dict[str, str]], str]:
    """(the AI's answer if it is safe to print else None, what was wrong with it)."""
    if not isinstance(got, Mapping):
        return None, "not an answer"
    usual = brief["usual choice"]
    allowed = {usual["id"]: usual, **{o["id"]: o for o in brief["other choices"]}}
    if got.get("id") not in allowed:
        return None, "not one of the choices"
    if got["id"] != usual["id"] and got.get("because") not in {e["id"] for e in brief["evidence"]}:
        return None, "a different choice with nothing from the student behind it"
    why = " ".join(str(got.get("why") or "").split())
    hello = " ".join(str(got.get("greeting") or "").split())
    if not why or len(why.split()) > 38 or "!" in why:
        return None, "empty, too long or shouting"
    if _NOT_ALLOWED.search(why) or _PIECES.search(why):
        return None, "a word it may not use"
    given = json.dumps([brief["evidence"], brief["just happened"], allowed[got["id"]]], ensure_ascii=False).lower()
    if any(m.group(0).lower() not in given for m in _UNSEEN.finditer(why)):
        return None, "about a position it was not shown"
    won = brief.get("_success")
    if won and not _SAYS_SO[won].search(why + " " + hello):
        return None, "doesn't say what went well"
    if len(hello.split()) > 14 or _NOT_ALLOWED.search(hello) or _PIECES.search(hello) or _UNSEEN.search(hello) or "!" in hello:
        hello = ""
        if won and not _SAYS_SO[won].search(why):
            return None, "doesn't say what went well"
    return {"id": str(got["id"]), "why": why, "greeting": hello}, ""


async def _ask(brief: Mapping[str, Any], user_id: str, llm: Optional[LLM] = None) -> Any:
    from llm_service import call_llm, usage_context

    with usage_context(surface="home_coach", user_id=user_id):
        text = await asyncio.wait_for(
            (llm or call_llm)(SYSTEM, json.dumps({k: v for k, v in brief.items() if not k.startswith("_")}, ensure_ascii=False),
                              model=MODEL, max_tokens=2000, reasoning_effort=EFFORT), 60)
    found = re.search(r"\{.*\}", str(text or ""), re.S)
    return json.loads(found.group(0)) if found else None


async def think(db, user_id: str, key: str, brief: Mapping[str, Any], llm: Optional[LLM] = None) -> Optional[Dict[str, str]]:
    got, wrong = check(await _ask(brief, user_id, llm), brief)
    if got:
        await _save(db, user_id, {"ai": {**got, "key": key, "at": _now().isoformat()}})
    else:
        logger.info("home: the coach's pick was not used for %s: %s", user_id, wrong)
    return got


def _start(db, user_id: str, key: str, brief: Mapping[str, Any]) -> bool:
    """One look behind the page. True while it is running."""
    task = _running.get(user_id)
    if task and not task.done():
        return True
    tried = _tried.get(user_id)
    if tried and tried[0] == key and time.monotonic() - tried[1] < TRY_AGAIN_S:
        return False
    if len(_tried) > 5000:
        _tried.clear()
    _tried[user_id] = (key, time.monotonic())

    async def run() -> None:
        try:
            await think(db, user_id, key, brief)
        except Exception as exc:                               # noqa: BLE001
            logger.warning("home: the coach could not choose (%s: %s)", type(exc).__name__, str(exc)[:120])
        finally:
            _running.pop(user_id, None)

    _running[user_id] = asyncio.create_task(run())
    return True
