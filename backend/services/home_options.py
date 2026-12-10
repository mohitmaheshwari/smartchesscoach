"""What the coach could ask this student to do right now. Only things that work.

Each option is checked before it is offered: a link that would open an empty
page is never built. `plain_choice` picks one by simple rules; the AI, when it
is there, may pick a different one from the same list and nothing outside it.

    {id, kind, key, title, why, button, where, href, rank}

Three marks say why an option may be recommended while the student is working
on something: `about` (it teaches that), `first` (something of theirs is
waiting: a game half played, a new one to look at), `after` (it follows what
they just did). With a focus on the page, nothing else is recommended.

`why` is always a whole reason in itself, so Home reads properly with the AI
switched off.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Mapping, Optional, Sequence

from services import home_activity as ha

logger = logging.getLogger(__name__)

JUST_NOW = timedelta(hours=12)
FULL_SESSION = 5            # this many things done in...
SESSION = timedelta(hours=2)
LEFT_TWICE = 2
FRESH = 60                  # a review ranked at least this is of a game just played


def _option(kind: str, key: str, title: str, why: str, button: Optional[str], *, where: str = "page",
            href: Optional[str] = None, rank: int = 0) -> Dict[str, Any]:
    return {"id": f"{kind}:{key}" if key else kind, "kind": kind, "key": key, "title": title, "why": why,
            "button": button, "where": where, "href": href, "rank": rank}


# ---------------------------------------------------------------------------
# the last thing that was really done
# ---------------------------------------------------------------------------
def last_done(events: Sequence[Mapping[str, Any]], now: Optional[datetime] = None) -> Optional[Mapping[str, Any]]:
    now = now or datetime.now(timezone.utc)
    return next((e for e in events if e["outcome"] in ha.REAL and now - e["at"] < JUST_NOW), None)


def done_lately(events: Sequence[Mapping[str, Any]], now: Optional[datetime] = None) -> int:
    now = now or datetime.now(timezone.utc)
    return sum(1 for e in events if e["outcome"] in ha.REAL and now - e["at"] < SESSION and e["kind"] != "chat")


# ---------------------------------------------------------------------------
# the options
# ---------------------------------------------------------------------------
def lesson_option(lesson: Optional[Mapping[str, Any]]) -> Optional[Dict[str, Any]]:
    view = (lesson or {}).get("view")
    if not view:
        return None
    if view["kind"] == "placement":
        return _option("lesson", "placement", "Three quick questions on the board",
                       "Then I know which lesson to start you on. It's fine not to know.", "Start", where="here", rank=90)
    key, title = str(view["class_id"]), str(view["title"])
    if lesson["state"] == "open" and lesson.get("begun"):
        return _option("lesson", key, title, "You're partway through this one. Let's finish it.", "Carry on",
                       where="here", rank=90)
    done = lesson.get("passed") or []
    last = next((s for s in reversed(lesson.get("sessions") or []) if s.get("finished_at")), None)
    if last and last.get("class_id") == key and not last.get("passed"):
        why = "The check at the end didn't go through last time, so let's do it once more."
    elif lesson.get("asked"):
        why = "It's the thing that was hard in the questions you answered."
    elif done:
        why = "You finished the one before it, so this is the next step."
    else:
        why = "This is the right place to start."
    return _option("lesson", key, title, why, "Start", where="here", rank=90)


def position_option(moment: Optional[Mapping[str, Any]], focus_topic: Optional[str] = None) -> Optional[Dict[str, Any]]:
    if not moment:
        return None
    s = moment["situation"]
    if s.get("diagnostic"):
        return _option("position", s["position_id"], "One you tried before",
                       "This one was hard the first time. Let's see if you can find it now.", "Try it", where="here", rank=71)
    if focus_topic == "time_management":
        return _option("position", s["position_id"], "One position from your own game",
                       "We're working on giving the hard moves more time. So take your time over this one.", "Try it",
                       where="here", rank=68)
    why = {"piece_safety": "They could take the piece you moved here. Let's see if you can keep it safe this time.",
           "opponent_threats": "They had something planned here. Let's see if you can stop it this time.",
           "missed_tactic": "There was something good here for you. Let's see if you can find it this time."}.get(
               s["topic_key"], "It came up in your own game, so it's worth a second look.")
    return _option("position", s["position_id"], "One position from your own game", why, "Try it", where="here", rank=68)


def game_option(events: Sequence[Mapping[str, Any]], applied: Optional[Mapping[str, Any]] = None) -> Optional[Dict[str, Any]]:
    """Their newest game that has been read and not gone through yet."""
    been = {e["key"] for e in events if e["kind"] == "review" and e["outcome"] == ha.DONE}
    newest = next((e for e in events if e["kind"] == "game" and e.get("read") and e["href"]), None)
    if not newest or newest["key"] in been:
        return None
    fresh = datetime.now(timezone.utc) - newest["at"] < timedelta(days=3)
    if applied and applied["game_id"] == newest["key"]:
        return _option("review", newest["key"], "Your last game", f"{applied['text']} Let's look at that moment.",
                       "Look at it with me", href=applied["href"], rank=74 if fresh else 58)
    return _option("review", newest["key"], "Your last game",
                   f"{newest['text']} I've read it. Let's look at the moment that mattered." if fresh
                   else "We haven't gone through your last game yet.", "Look at it with me",
                   href=newest["href"], rank=66 if fresh else 45)


def resume_option(events: Sequence[Mapping[str, Any]], now: Optional[datetime] = None) -> Optional[Dict[str, Any]]:
    now = now or datetime.now(timezone.utc)
    e = next((e for e in events if e["kind"] == "coach_game" and now - e["at"] < JUST_NOW), None)
    return _option("play", e["key"], "Finish our game", "You have a game with me still going.", "Carry on",
                   href=e["href"], rank=80) if e else None


def practice_option(topic: Optional[str], link: Optional[Mapping[str, str]]) -> Optional[Dict[str, Any]]:
    if not link:
        return None
    name = ha.topic_name(topic) or "what we're working on"
    return _option("practice", str(topic or ""), f"Practise {name}", "A few positions on the thing we're working on.",
                   "Practise", href=link["href"], rank=50)


def opening_option(learning: Optional[Mapping[str, Any]]) -> Optional[Dict[str, Any]]:
    why = {"still_happening": "This spot came up in a new game, and you made the same choice. Let's look again.",
           "practised_with_help": "You found the move with help last time. Let's see you find it alone.",
           "studied": "You've looked at this one. Now find the move yourself."}
    items = [i for i in (learning or {}).get("objectives") or [] if i.get("href") and i.get("bucket") in why]
    if not items:
        return None
    item = min(items, key=lambda i: list(why).index(i["bucket"]))
    return _option("opening", str(item.get("lesson_key") or ""), str(item.get("opening_name") or "Your opening"),
                   why[item["bucket"]], "Carry on", href=item["href"], rank=40)


def diagnostic_option(seen: Mapping[str, Any], link: Optional[Mapping[str, str]], stage: str
                      ) -> Optional[Dict[str, Any]]:
    """What the diagnostic would ask next, while there are few games to go on.
    What it found is the focus, and `taught_option` is the way to it."""
    if not seen:
        return None
    if seen.get("run") in ("none", "in_progress") and not seen.get("answered") and stage == "no_games":
        return _option("practice", "diagnostic", "Show me how you play", "A few positions, so I know where to start with you.",
                       "Start", href="/diagnostic", rank=66)
    if seen.get("run") == "in_progress" and stage == "no_games":
        return _option("practice", "diagnostic", "Carry on with the positions", "You're partway through. The rest helps me know where to start.",
                       "Carry on", href="/diagnostic", rank=66)
    found = seen.get("next") or {}
    if not seen.get("leads") or not found or not link:
        return None
    if found["kind"] == "ask_again":
        return _option("practice", f"shown:{found['idea']}", str(found["name"]), str(found["say"]), "Try it",
                       href=link["href"], rank=62)
    return None


def taught_option(focus: Optional[Mapping[str, Any]]) -> Optional[Dict[str, Any]]:
    """The page that teaches what the diagnostic found hard."""
    link = (focus or {}).get("link")
    if not link or not focus.get("idea"):
        return None
    return _option("practice", f"shown:{focus['idea']}", str(focus["title"]),
                   f"{focus['what_to_do']} It was hard in the positions you tried.", str(link["label"]), href=link["href"], rank=72)


def clock_option(focus_topic: Optional[str], advice: Optional[Mapping[str, Any]]) -> Optional[Dict[str, Any]]:
    """A game with time to think, when time is what we're working on or what loses their games."""
    if focus_topic != "time_management" and not advice:
        return None
    if advice:
        return _option("play", "clock", "A game with time to think",
                       f"{advice['headline']} So let's play one where you can stop and think.", "Play",
                       href="/play-with-coach", rank=70 if focus_topic == "time_management" else 57)
    return _option("play", "clock", "A game with time to think",
                   "We're working on giving the hard moves more time. Let's try it in a game.", "Play",
                   href="/play-with-coach", rank=70)


def play_option(stage: str) -> Dict[str, Any]:
    if stage == "no_games":
        return _option("play", "first", "Play your first game with me",
                       "I haven't seen you play yet. One game shows me where to start.", "Play", href="/play-with-coach", rank=58)
    return _option("play", "new", "Play a game with me", "Let's play one while I read yours." if stage == "reading"
                   else "Let's try it in a real game.", "Play",
                   href="/play-with-coach", rank=44)


CONNECT = _option("play", "connect", "Connect your games", "Then I can read the games you've already played.",
                  "Connect", href="/import", rank=64)
WATCH = _option("watch", "", "Watch a strong game together", "Guess the moves, and I'll tell you the idea behind them.",
                "Watch", href="/watch", rank=30)
COUNT = _option("practice", "calculation", "Work it out in your head",
                "One position, no moving the pieces, until you're sure.", "Try it", href="/calculation-test", rank=28)
REST = _option("rest", "", "That's enough for now", "You've done a lot already. Play a game, or come back later.", "Play a game",
               href="/play-with-coach", rank=0)


# ---------------------------------------------------------------------------
# choosing, by plain rules
# ---------------------------------------------------------------------------
def _set(options: List[Dict[str, Any]], match, by: int, why: Optional[str] = None) -> None:
    for o in options:
        if match(o):
            o["rank"] += by
            if why:
                o.update(why=why, after=True)


def rank(options: List[Dict[str, Any]], events: Sequence[Mapping[str, Any]], *,
         opened: Optional[Mapping[str, Any]] = None, now: Optional[datetime] = None) -> List[Dict[str, Any]]:
    """The options, best first, after what the student just did."""
    now = now or datetime.now(timezone.utc)
    options = [dict(o) for o in options]
    if not options:
        return []
    last = last_done(events, now)

    if last and last["kind"] == "position":
        name = ha.topic_name(last.get("topic")) or "this"
        cause = last.get("cause")
        if last["outcome"] == ha.ALONE:
            _set(options, lambda o: o["kind"] == "position", -15, "You found the last one on your own. Here's another.")
            _set(options, lambda o: o["kind"] == "play" and o["key"] in ("new", "first"), 40,
                 "You found that on your own. Now see if it holds up in a game.")
        elif last["outcome"] == ha.HELP and cause in (None, "unknown"):
            _set(options, lambda o: o["kind"] == "position", 5,
                 "You got there with help last time. Let's see you find one alone.")
            _set(options, lambda o: o["kind"] == "practice" and o["key"] != "calculation", 25,
                 "You got there with help. Let's see you find some alone.")
        elif last["outcome"] in (ha.HELP, ha.TRIED):
            if cause == "doubted":
                _set(options, lambda o: o["key"] == "calculation", 60,
                     "You saw it and didn't trust it. Let's practise checking an idea until you're sure.")
            elif cause == "miscounted":
                _set(options, lambda o: o["key"] == "calculation", 60,
                     "You saw it, and the counting went wrong. So let's practise working it out to the end.")
            elif cause == "misjudged":
                _set(options, lambda o: o["kind"] == "review", 40,
                     "You saw it, and chose something else. Let's look at how to weigh that up, in your own game.")
                _set(options, lambda o: o["kind"] == "watch", 35,
                     "You saw it, and chose something else. Let's see how a strong player weighs that up.")
            elif cause == "not_seen":
                _set(options, lambda o: o["kind"] == "practice" and o["key"] != "calculation", 35,
                     f"That one was hard to see. A few more on {name}, so you spot it sooner.")
                _set(options, lambda o: o["kind"] == "position", 15, "That one was hard to see. Let's try another like it.")
            else:
                _set(options, lambda o: o["kind"] == "position", 15, "Let's go at the same idea again, with a new position.")
    elif last and last["kind"] in ("puzzles", "calculation"):
        well = last.get("all_right") or last["outcome"] == ha.ALONE
        _set(options, lambda o: o["kind"] == "practice", -35)
        if well:
            _set(options, lambda o: o["kind"] == "play" and o["key"] in ("new", "first"), 30,
                 "Those puzzles went well. Now see if you spot it in a game.")
        _set(options, lambda o: o["kind"] == "position", 8,
             "You've done some puzzles. Now the same idea, in a position from your own game.")
        _set(options, lambda o: o["id"].startswith("position:dx:"), 0,
             "You've done some puzzles. Now the same idea, in one you tried before.")
    elif last and last["kind"] == "game":
        _set(options, lambda o: o["kind"] == "review", 20)
        _set(options, lambda o: o["kind"] == "play" and o["key"] == "new", -25)
    elif last and last["kind"] == "review":
        _set(options, lambda o: o["kind"] == "review", -30)
        _set(options, lambda o: o["kind"] == "position", 10, "We went through your game. Now try one position yourself.")
    elif last and last["kind"] == "watch":
        _set(options, lambda o: o["kind"] == "watch", -40)
        _set(options, lambda o: o["kind"] == "play" and o["key"] == "new", 25,
             "You watched someone else think it through. Now it's your turn.")
    elif last and last["kind"] == "opening":
        _set(options, lambda o: o["kind"] == "opening", -30)
        _set(options, lambda o: o["kind"] == "play" and o["key"] == "new", 25,
             "You worked on your opening. Now try it in a game.")
    elif last and last["kind"] == "chat":
        _set(options, lambda o: o["kind"] == "position", 5)

    # Looked at an opening and stopped there: the next step is theirs to play.
    newest = next((e for e in events if now - e["at"] < JUST_NOW), None)
    if newest and newest["kind"] == "opening" and newest["outcome"] == ha.OPENED:
        _set(options, lambda o: o["kind"] == "opening", 35)

    # Opened and left: the same thing again once, then something else.
    if opened and opened.get("id") and int(opened.get("count") or 0) >= LEFT_TWICE:
        _set(options, lambda o: o["id"] == opened["id"], -45)

    if done_lately(events, now) >= FULL_SESSION:
        options.append({**REST, "rank": 200})
    options.sort(key=lambda o: -o["rank"])
    if any(o.get("about") for o in options) and not fits(options[0]):
        # Never name one thing and recommend another. Left twice, they've said no to that one.
        left = opened["id"] if opened and int(opened.get("count") or 0) >= LEFT_TWICE else None
        best = next((o for o in options if fits(o) and o["id"] != left), None)
        if best:
            options.remove(best)
            options.insert(0, {**best, "rank": options[0]["rank"] + 1})
    return options


def fits(option: Mapping[str, Any]) -> bool:
    """May be recommended while something is named as what we're working on."""
    return option["kind"] == "rest" or any(option.get(k) for k in ("about", "first", "after"))
