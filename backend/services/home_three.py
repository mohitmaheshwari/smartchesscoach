"""Home 3: Home 1's day and plan, with Home 2's conversation as the coach's message.

Scope: chessguru_tasks/HOME2_CONV/combined_home_step1.md, approved by the
coordinator on 14 Dec 2026 (Mohit's master spec, sections 4-11 and 40-43).

Nothing here is a second store:
  - the day is the daily plan's own document (services/daily_plan.py); the
    size the student picks is written there, as on /home;
  - the coach's message is Home 2's conversation (services/home_two_student);
  - the weekly plan is the coach file's plan (services/player_coach_plan);
  - the rating goal is ONE field on the user document, GOAL_FIELD, which the
    welcome screen writes too.

What this file adds is the choice of the day's activities by size: the size
changes which activities appear and how deep they go, not only how many.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Mapping, Optional, Sequence

logger = logging.getLogger(__name__)

# One field, shared with the welcome screen (WELCOME_BY_LEVEL.md): the rating
# the student says they would like to reach.
GOAL_FIELD = "rating_goal"
GOAL_LOWEST = 400
GOAL_HIGHEST = 3000
GOAL_STEPS = (200, 400, 600)

SLOT_LABEL = {"reflect": "Reflect", "fix": "Fix", "new": "New", "look_back": "Look back", "develop": "Develop",
              "play": "Apply"}
# REFLECT and FIX about the same topic are one row (brief section 5: "do not
# duplicate the work"; HOME_AND_MY_COACH scope, piece 2).
REFLECT_AND_FIX = "Reflect and fix"

_NUMBER_WORDS = ("no", "one", "two", "three", "four", "five", "six", "seven",
                 "eight", "nine", "ten")

# Games from the coach's own board are not "games you played" for this line:
# the coach was there.
_NOT_THEIR_GAMES = ("coach", "chessguru")


def count_words(n: int) -> str:
    """Player text carries no numbers except ratings and clock times."""
    return _NUMBER_WORDS[n] if 0 <= n < len(_NUMBER_WORDS) else "more than ten"


# --------------------------------------------------------------------------
# The greeting (master spec section 6)
# --------------------------------------------------------------------------
def since_line(visited_before: bool, played: int, analysed: int, has_new: bool) -> Optional[str]:
    """What has happened since the student was last here, from what is stored.

    "I have been through them" only when every one of those games has been
    read (coordinator, 14 Dec, correction b): a game still in the queue has
    not been reviewed, and saying so would be false."""
    if not visited_before:
        return None
    if played > 0:
        games = "a game" if played == 1 else f"{count_words(played)} games"
        line = f"You have played {games} since we last spoke."
        if analysed >= played:
            line += " I have been through it." if played == 1 else " I have been through all of them."
        return line
    if has_new:
        return ("You have not played since we last spoke, but there is something "
                "new I would like to show you today.")
    return "You have not played since we last spoke."


async def last_visit_day(db, user_id: str, today: str) -> Optional[str]:
    """The last day before today the student opened a coach page. Read before
    this visit is recorded, so a reload never turns into "since today"."""
    from services.player_coach_file import VISITS_COLLECTION

    doc = await db[VISITS_COLLECTION].find_one({"user_id": user_id}, {"_id": 0, "days": 1})
    earlier = [d for d in (doc or {}).get("days") or [] if isinstance(d, str) and d < today]
    return max(earlier) if earlier else None


async def games_since(db, user_id: str, day: str) -> Dict[str, int]:
    """Games played after `day` (an ISO date), and how many of them are read."""
    start = datetime.fromisoformat(day).replace(tzinfo=timezone.utc) + timedelta(days=1)
    from services.standard_chess import without_variants

    rows = without_variants(await db.games.find(
        {"user_id": user_id, "played_at_utc": {"$gte": start},
         "platform": {"$nin": list(_NOT_THEIR_GAMES)}},
        {"_id": 0, "is_analyzed": 1, "pgn": 1, "opening": 1},
    ).limit(50).to_list(None))
    return {"played": len(rows), "analysed": sum(1 for r in rows if r.get("is_analyzed"))}


# --------------------------------------------------------------------------
# The journey strip (section 7)
# --------------------------------------------------------------------------
def goal_choices(rating: Optional[int]) -> List[int]:
    """Three goals above where the student is, in round hundreds."""
    if not rating:
        return []
    base = (int(rating) // 100 + 1) * 100
    return [g for g in (base + s - 100 for s in GOAL_STEPS) if GOAL_LOWEST <= g <= GOAL_HIGHEST]


def valid_goal(value: Any) -> Optional[int]:
    try:
        goal = int(value)
    except (TypeError, ValueError):
        return None
    return goal if GOAL_LOWEST <= goal <= GOAL_HIGHEST else None


def strip(rating: Optional[int], goal: Optional[int], working_on: Optional[str]) -> Dict[str, Any]:
    """Only what is measured. No goal stored: no "aiming for" at all."""
    out: Dict[str, Any] = {}
    if rating:
        out["rating"] = int(rating)
    if goal and (not rating or goal > int(rating)):
        out["goal"] = int(goal)
    if working_on:
        out["working_on"] = working_on
    return out


# --------------------------------------------------------------------------
# Today's coaching (sections 9 and 10)
# --------------------------------------------------------------------------
def _done_recently(history: Sequence[Mapping[str, Any]], slot: str) -> str:
    """The latest day a task in this slot was finished, or "" for never."""
    days = [doc.get("day") or "" for doc in history
            for t in doc.get("tasks") or [] if t.get("slot") == slot and t.get("done_at")]
    return max(days) if days else ""


def _step_play(file: Mapping[str, Any], skip_ref: Optional[str]) -> Optional[Dict[str, Any]]:
    """This week's step, as a position from the student's own games to play."""
    for step in ((file.get("plan") or {}).get("steps") or []):
        if not step.get("this_week"):
            continue
        for item in ((step.get("work") or {}).get("play") or []):
            if item.get("fen") and item.get("ref") != skip_ref:
                return {"kind": "play_position", "action": "play_position",
                        "title": "Practise from a position in one of your games, with your coach.",
                        "text": "Use what you are working on this week. Your next rated games show if it stuck.",
                        "position": {k: item.get(k) for k in ("fen", "user_color", "source_game_id")},
                        "step_key": step.get("key"), "ref": item.get("ref")}
    return None


def same_topic(talk_topic: Any, practice: Optional[Mapping[str, Any]]) -> bool:
    """Is the week's practice about the talk's topic? The practice's plan
    step (habit:gap:<topic>:...) against the talk's coach-memory topic, both
    in their counted names (fork -> missed_tactic). False when either is
    unknown: two rows are safer than hiding the practice."""
    mine = _game_topic(talk_topic)
    return bool(mine) and plan_step_topic((practice or {}).get("step_key")) == mine


def activities(tasks: Sequence[Mapping[str, Any]], size: str,
               history: Sequence[Mapping[str, Any]], has_talk: bool,
               file: Optional[Mapping[str, Any]] = None,
               talk_topic: Optional[str] = None) -> List[Dict[str, Any]]:
    """The day's activities for this size, from the day's stored tasks.

    Approved proposal (combined_home_step1.md, section 4):
      short   Fix, plus ONE of New or Apply: whichever the student did less
              recently, New when tied.
      normal  Fix, New, Look back (else the week's Develop, else Apply).
      long    all of them, Develop included, and Apply goes one step deeper:
              this week's idea played from the student's own game when one
              exists.

    REFLECT (piece 2 of HOME_AND_MY_COACH/scope.md): the coach's talk about
    a move, when there is one, takes Fix's place in the sizes above. When the
    week's practice is about the same topic, the two are ONE row, "Reflect
    and fix", and the practice is not listed again. When it is about another
    topic, the practice is its own Fix row: on Normal with a look back when
    one is due today (the stored look_back task), else New, and no Apply; on
    Long as a fifth row. Short stays two items, the talk and one more.
    Nothing is nested under the talk: that read as two items in one.
    """
    by_slot = {t.get("slot"): dict(t) for t in tasks if t.get("slot")}
    practice = by_slot.get("fix")
    new, look, play = by_slot.get("new"), by_slot.get("look_back"), by_slot.get("play")
    # Develop (once a week, daily_plan.pick_develop) is chosen like a look
    # back on Normal: it is there for this week only, a play game is not.
    develop = by_slot.get("develop")

    out: List[Dict[str, Any]] = []
    merged = has_talk and practice is not None and same_topic(talk_topic, practice)
    # The practice as its own row, beside a talk on another topic.
    beside = practice if has_talk and practice and not merged and size != "short" else None
    if has_talk:
        out.append({"slot": "reflect", "kind": "talk", "id": "talk",
                    "title": "Talk through a move from your last game.",
                    "anchor": "coach-message", **({"label": REFLECT_AND_FIX} if merged else {})})
        if beside:
            out.append(beside)
    elif practice:
        out.append(practice)

    if size == "short":
        if new and play:
            out.append(play if _done_recently(history, "new") > _done_recently(history, "play") else new)
        elif new or play:
            out.append(new or play)
    elif size == "normal":
        # Beside a practice on another topic, one more: a look back that is
        # due today, else New. A look back has a date and loses value if it
        # waits; a new idea loses nothing by waiting a day (coordinator, 14 Dec).
        out += [t for t in ((look or new,) if beside else (new, look or develop or play)) if t]
    else:
        # Skip the practice's own position only when the practice is shown;
        # behind a conversation on its topic it is not, so not a repeat.
        shown_practice = (practice or {}).get("ref") if (beside or not has_talk) else None
        deeper = _step_play(file or {}, shown_practice)
        if deeper:
            deeper = {**deeper, "slot": "play", "id": (play or {}).get("id") or deeper.get("id")}
        out += [t for t in (new, look, develop, deeper or play) if t]
    for one in out:
        one["label"] = one.get("label") or SLOT_LABEL.get(one.get("slot"), "")
    return out


async def day(db, user_id: str, tz: Optional[str], file: Mapping[str, Any],
              has_talk: bool = True, store: bool = True,
              talk_topic: Optional[str] = None) -> Dict[str, Any]:
    """Today's activities, from the daily plan's own document."""
    from services import daily_plan as dp

    plan = await dp.today(db, user_id, tz, store=store, rows=True)
    if plan.get("state") != "ready":
        return {"state": plan.get("state") or "building"}
    # The rows as today() left them, not the stored row read again: on a
    # view-as (store=False) the re-pick is never written, so the stored row
    # still held the old words (R173, coordinator 23 Dec).
    tasks = plan.get("rows") or []
    chosen = plan.get("size") or dp.DEFAULT_SIZE
    history = await db[dp.COLLECTION].find(
        {"user_id": user_id, "day": {"$lt": plan["day"]}},
        {"_id": 0, "day": 1, "tasks.slot": 1, "tasks.done_at": 1},
    ).sort("day", -1).limit(14).to_list(None)
    keep = ("id", "slot", "kind", "action", "title", "text", "url", "position", "count",
            "clock", "label", "anchor", "then", "step_key", "ref", "ticks")
    shown = []
    for t in activities(tasks, chosen, history, has_talk, file, talk_topic):
        # A fix:find row opens the review find-first and ticks from the guess.
        t = dp.served(t)
        row = {k: t.get(k) for k in keep if t.get(k) is not None}
        row["done"] = bool(t.get("done_at"))
        if isinstance(row.get("then"), list):
            row["then"] = [{k: x.get(k) for k in keep if x.get(k) is not None}
                           | {"done": bool(x.get("done_at"))} for x in map(dp.served, row["then"])]
        shown.append(apply_row(row, plan["day"], talk_topic, file))
    return {"state": "ready", "day": plan["day"], "size": chosen, "sizes": list(dp.SIZES),
            "activities": shown,
            "has_new": any(t.get("slot") == "new" for t in tasks),
            "working_on": _this_week_title(file)}


# --------------------------------------------------------------------------
# Apply opens the new Play with Coach with today's lesson (scope piece 6)
# --------------------------------------------------------------------------
PWC2 = "/play-with-coach-2"
# Ticked when the game started from the row ends (daily_plan.
# applied_games_ended), not when the row is opened.
TICKS_ON_GAME_END = "game_end"


def lesson_of_day(talk_topic: Optional[str], file: Optional[Mapping[str, Any]]) -> Optional[str]:
    """The lesson key a game today carries: the talk's topic, else this
    week's step's topic, through Home 2's own lesson list. None without one."""
    from services.home_two_student import _lesson_of_topic

    topics = [_game_topic(talk_topic)]
    for step in ((file or {}).get("plan") or {}).get("steps") or []:
        if step.get("this_week"):
            topics.append(plan_step_topic(step.get("key")))
    for topic in topics:
        lesson = _lesson_of_topic(topic) if topic else None
        if lesson:
            return lesson["key"]
    return None


def apply_row(row: Dict[str, Any], day_iso: str, talk_topic: Optional[str],
              file: Optional[Mapping[str, Any]]) -> Dict[str, Any]:
    """The Apply row as My Coach, Home 3 and the dashboard open it: the new
    Play with Coach, the day's lesson, and which row it came from, so the
    game's end can tick it. Only the coach game and the position from his
    games; a trap, a clock or the first game are left as they are."""
    from urllib.parse import urlencode

    if row.get("slot") != "play":
        return row
    mark = {"apply": row.get("id") or "", "day": day_iso}
    # First: Long's deeper Apply keeps the coach game's id (activities()).
    if row.get("action") == "play_position" and row.get("position"):
        return {**row, "practice_url": f"{PWC2}?{urlencode({'mode': 'practice', **mark})}",
                "ticks": TICKS_ON_GAME_END}
    if row.get("id") == "play:coach" and row.get("action") == "open":
        lesson = lesson_of_day(talk_topic, file)
        query = {**({"lesson": lesson} if lesson else {}), **mark}
        return {**row, "url": f"{PWC2}?{urlencode(query)}", "ticks": TICKS_ON_GAME_END}
    return row


def _this_week_title(file: Mapping[str, Any]) -> Optional[str]:
    for step in ((file or {}).get("plan") or {}).get("steps") or []:
        if step.get("this_week") and step.get("title"):
            title = str(step["title"]).strip()
            return title[:1].lower() + title[1:]
    return None


# --------------------------------------------------------------------------
# The page
# --------------------------------------------------------------------------
async def page(db, user: Mapping[str, Any], tz: Optional[str], store: bool = True,
               surface: str = "home_3", present_talk: bool = True) -> Dict[str, Any]:
    """The whole page in one answer: greeting, strip, today, and the coach's
    message (Home 2's conversation), so Fix knows whether there is a talk.

    `surface`: the page asking, for the visit and coach memory's events. My
    Coach (/my-coach) reads this same answer as its "my_coach" (HOME_AND_MY_
    COACH scope, piece 3): one day, one talk, two pages showing them.

    `present_talk` False: the page asking does not show the talk (the Home
    dashboard, piece 5), so coach memory must not record it as presented
    there. The visit is still recorded."""
    from routes.home import coach_file_for
    from services import daily_plan as dp
    from services import home_two_student
    from services import player_coach_file as pcf

    user_id = str(user.get("user_id"))
    today_iso = dp.local_day(datetime.now(timezone.utc), dp.zone(tz)).isoformat()
    before = await last_visit_day(db, user_id, today_iso)
    since = await games_since(db, user_id, before) if before else {"played": 0, "analysed": 0}
    # View-as (store False) reads the same pick and writes nothing.
    conversation = await home_two_student.talk(db, user_id, write=store, with_day=True, tz=tz)
    move_talk = conversation if conversation and not conversation.get("day") else None
    file = await coach_file_for(user_id)
    today = await day(db, user_id, tz, file, has_talk=bool(move_talk), store=store,
                      talk_topic=(move_talk or {}).get("topic_key"))
    if conversation and conversation.get("day"):
        # No move to talk about: the coach names today's step instead of going
        # silent (coordinator, 14 Dec). Nothing but the pick and today's steps.
        conversation = home_two_student.day_talk(conversation, today.get("activities") or [],
                                                 with_button=False)
    lead_on_page(today, conversation)
    if store:
        await pcf.record_visit(db, user_id, surface)
        if move_talk and present_talk:
            # Home 3 calls talk() itself, so the GET /home-2/talk hook that
            # records "presented" never runs here. It never raises.
            from services import coaching_relationship
            await coaching_relationship.home_presented(db, user_id, conversation, surface=surface)

    account = await db.users.find_one({"user_id": user_id},
                                      {"_id": 0, GOAL_FIELD: 1, "self_assessed_level": 1}) or {}
    # Only a measured rating (section 7): with no games read, the number would
    # be a default or a guess.
    # The one coaching rating, the median of recent games (rating_resolver),
    # not the coach file's own number: Home 3 showed 1321 while the rest of
    # the app read another (tester, 14 Dec).
    rating = None
    if file.get("state") == "ready" and not file.get("no_games"):
        from services.rating_resolver import resolve_coaching_rating

        rating = (await resolve_coaching_rating(db, user_id)).get("rating")
    goal = valid_goal(account.get(GOAL_FIELD))
    return {
        "since": since_line(bool(before), since["played"], since["analysed"],
                            bool(today.get("has_new"))),
        "strip": strip(rating, goal, lesson_of_the_day(conversation, today)),
        "ask_goal": None if goal else (goal_choices(rating or _self_assessed(account)) or None),
        "today": today,
        "conversation": conversation or None,
        # What carries over from last week, in one line (coach memory's WEEK
        # contract; reads only, so view-as is safe). None when nothing does.
        "week_line": await week_line(db, user_id),
        "view_as": not store,
        # The way in for a student who is still learning how the pieces move,
        # or who has no games yet: shown where Today would otherwise be empty
        # (coordinator, 14 Dec).
        "learn_the_moves": learns_the_moves(account, file),
    }


# --------------------------------------------------------------------------
# What carries over from last week (coach memory's WEEK contract)
# --------------------------------------------------------------------------
_TALK_EVENTS = ("discussed", "advice_given")
_A_WEEK = timedelta(days=7)
# One kept chance is not "going better", the same way one slip is not a
# weakness (coach-memory window, 14 Dec). "Going better" needs as many
# chances as the watch's own "improving" (coaching_relationship.
# IMPROVING_MIN_CHANCES); "came back" needs two missed, the "missed in real
# games at least twice" of knows_but_not_applying. Starting picks, like those.
CAME_BACK_MIN_CHANCES = 2


# The plan card's last-week verdict (player_plan_week) that the week line
# must not contradict on the same topic, by what the week line would say
# (coordinator, 14 Dec: never "came back" next to "kept"). "Not enough games
# to tell yet" next to "going better" reads as a contradiction too.
# "Came back" next to "kept" falls back whatever the topics: a student reads
# the page as one voice (coordinator, 14 Dec).
PLAN_CLASH = {"applied": frozenset({"not_yet", "no_chance"}), "repeated": frozenset({"kept"})}


def _game_topic(key: Any) -> Optional[str]:
    """A coach-memory game topic in its counted name (fork -> missed_tactic,
    opponent_threats -> king_safety); None for a lesson topic."""
    from services.coaching_relationship import _SAME_AS

    key = str(key or "")
    if not key or key.startswith("lesson:"):
        return None
    return _SAME_AS.get(key, key)


def plan_step_topic(step_key: Any) -> Optional[str]:
    """habit:gap:<topic>:<subtype> -> the coach-memory topic; None for
    openings and knowledge steps."""
    parts = str(step_key or "").split(":")
    if len(parts) >= 3 and parts[0] == "habit" and parts[1] == "gap":
        return _game_topic(parts[2])
    return None


async def _plan_last_week(db, user_id: str, now: datetime) -> tuple:
    """(topic, status) of the verdict the plan card shows this week, read
    from the week's row (player_plan_week), or (None, None)."""
    from services.player_coach_file import week_start
    from services.player_plan_week import COLLECTION

    row = await db[COLLECTION].find_one({"user_id": user_id, "week_start": week_start(now)},
                                        {"_id": 0, "previous_step_key": 1, "verdict": 1})
    verdict = (row or {}).get("verdict") or {}
    if not verdict or verdict.get("replaced"):
        return None, None
    return plan_step_topic(row.get("previous_step_key")), verdict.get("status")


def carry_title(key: Any) -> Optional[str]:
    """A carried topic's name: game topics by coaching_objective, lessons by
    the curriculum map. None for a key with no name (then no line)."""
    key = str(key or "")
    if key.startswith("lesson:"):
        from services.curriculum_map import curriculum_map

        idea = curriculum_map().get(key[len("lesson:"):])
        return getattr(idea, "title", None) or None
    from services.coaching_objective import OBJECTIVE_TITLES

    return OBJECTIVE_TITLES.get(key)


def _at(value: Any) -> Optional[datetime]:
    from services.coaching_relationship import _when

    return _when(value)


async def _this_weeks_games_after_last_talk(db, user_id: str, events: Sequence[Mapping[str, Any]],
                                            now: datetime) -> bool:
    """Were the games this week's checks read all played after the topic's
    last talk? (coordinator, 14 Dec: "going better" only from games played
    after the last talk.) The checks are the `reassessed` events of the last
    7 days that found a chance in their new games: the same events coach
    memory's `this_week` adds up."""
    checks = [e for e in events if e.get("type") == "reassessed"
              and int((e.get("counts") or {}).get("new_chances") or 0) > 0
              and (_at(e.get("at")) or now - 2 * _A_WEEK) >= now - _A_WEEK]
    ids = sorted({str(g) for e in checks for g in e.get("games") or [] if g})
    if not ids:
        return False
    talk = next((e for e in reversed(list(events)) if e.get("type") in _TALK_EVENTS), None)
    talked = _at((talk or {}).get("at"))
    if not talked:
        return True
    rows = await db.games.find({"user_id": user_id, "game_id": {"$in": ids}},
                               {"_id": 0, "played_at_utc": 1}).to_list(None)
    played = [_at(r.get("played_at_utc")) for r in rows]
    return len(played) == len(ids) and all(p and p > talked for p in played)


async def week_line(db, user_id: str, now: Optional[datetime] = None) -> Optional[str]:
    """One line about the first carried priority, or None.

      better      "{Title} is going better in your games this week." -- this
                  week's games gave chances and every one was kept
                  (games_showed "applied" from `this_week`), with at least
                  IMPROVING_MIN_CHANCES chances, and those games
                  were played after the topic's last talk. Never says the
                  coaching caused it.
      came back   "{Title} came back in your games this week." -- every
                  chance this week was missed, at least two, same game rule
      still on    "Still with us from last week: {title}." -- two weeks or more,
                  and also when "better" or "came back" would point the other
                  way from the plan card's last-week verdict on the same
                  topic (PLAN_CLASH): one page never says both
    Only coach memory's `this_week` counts: its older `games_showed` came
    from the watch verdict, which counts every chance since the advice, so it
    said "applied" in a week of misses (coach-memory window, 14 Dec). No
    numbers. A postponed topic is not carried onto the page."""
    from services import coaching_relationship as cr

    now = now or datetime.now(timezone.utc)
    try:
        topics = await cr.read_topics(db, user_id)
        week = cr.week_carry(topics, now)        # the same read as GET /coach/week
        item = next((c for c in week.get("carry") or [] if not c.get("postponed")), None)
        title = carry_title((item or {}).get("key"))
        if not item or not title:
            return None
        small = title[:1].lower() + title[1:]
        verdict = await carry_verdict(db, user_id, item, topics, now)
        if verdict == "applied":
            return f"{title} is going better in your games this week."
        if verdict == "repeated":
            return f"{title} came back in your games this week."
    except Exception as exc:                                   # noqa: BLE001
        logger.warning("home_three: week unread (%s)", str(exc)[:160])
        return None
    if int(item.get("weeks") or 1) >= 2:
        return f"Still with us from last week: {small}."
    return None


async def carry_verdict(db, user_id: str, item: Mapping[str, Any],
                        topics: Sequence[Mapping[str, Any]], now: datetime) -> Optional[str]:
    """"applied" (going better) or "repeated" (came back) for one carried
    topic, only when every rule of week_line holds: this week's own games,
    enough chances, games played after the last talk, and no clash with the
    plan card's last-week verdict. None otherwise. Shared by the week line
    and the Home dashboard's watchlist, so the two never disagree."""
    from services import coaching_relationship as cr

    week_now = item.get("this_week") or {}
    shown = item.get("games_showed") if week_now else None
    enough = {"applied": cr.IMPROVING_MIN_CHANCES, "repeated": CAME_BACK_MIN_CHANCES}
    if shown not in enough or int(week_now.get("chances") or 0) < enough[shown]:
        return None
    doc = next((t for t in topics if t.get("topic_key") == item.get("key")), {})
    if not await _this_weeks_games_after_last_talk(db, user_id, doc.get("events") or [], now):
        return None
    try:
        plan_topic, plan_status = await _plan_last_week(db, user_id, now)
        clash = (plan_topic == _game_topic(item.get("key")) and plan_status in PLAN_CLASH[shown]) \
            or (shown == "repeated" and plan_status == "kept")
    except Exception as exc:                                   # noqa: BLE001
        # The card's verdict unread: say nothing either way rather than
        # risk the opposite of it.
        logger.warning("home_three: plan week unread (%s)", str(exc)[:160])
        clash = True
    return None if clash else shown


def lead_on_page(today: Dict[str, Any], conversation: Optional[Mapping[str, Any]]) -> None:
    """Mark the activities that are the day's one lesson (`lead`); the page
    folds the rest under it (tester, 14 Dec: four rules on one page).

    A talk about a move leads with Reflect (that talk) and Apply (its game); a
    day talk leads with the step it names; with no talk, the first activity.
    """
    acts = today.get("activities") or []
    if conversation and conversation.get("day"):
        lead = {conversation.get("slot")}
    elif conversation:
        lead = {"reflect", "play"}
    else:
        lead = {acts[0].get("slot")} if acts else set()
    for one in acts:
        one["lead"] = one.get("slot") in lead


def lesson_of_the_day(conversation: Optional[Mapping[str, Any]],
                      today: Mapping[str, Any]) -> Optional[str]:
    """The one thing the strip says we are working on: the talk's lesson,
    else this week's step, else the step a day talk names.

    A day talk never moves the strip off this week's step: after a game with
    the coach Home 3 said "working on Checkmate in one" above a plan saying
    "Leaving a piece where it can be taken" (tester, 14 Dec). Today's new
    idea is a step of the day, not what the week is working on."""
    if conversation and conversation.get("lesson"):
        words = str(conversation["lesson"])
        return words[:1].lower() + words[1:]
    if today.get("working_on"):
        return today.get("working_on")
    if conversation and conversation.get("day"):
        named = next((a for a in today.get("activities") or [] if a.get("lead")), None)
        if named and named.get("title") and conversation.get("pick") not in ("practice_waiting", "first_step"):
            # The step's own display name ("Fork"), as the card shows it.
            return str(named["title"])
    return None


def learns_the_moves(account: Mapping[str, Any], file: Mapping[str, Any]) -> Optional[str]:
    """"instead": the student said they are new to chess, so learning how the
    pieces move IS today; a day of tactics puzzles would be the wrong lesson.
    "offer": no games yet, but they know the rules; the day stays and the way
    into the moves sits under it. None: neither."""
    if account.get("self_assessed_level") == "learning_moves":
        return "instead"
    if (file or {}).get("no_games"):
        return "offer"
    return None


def _self_assessed(account: Mapping[str, Any]) -> Optional[int]:
    """Where the student said they are, for offering goals only, never shown
    as their rating."""
    from routes.settings import SELF_ASSESSED_LEVELS

    return SELF_ASSESSED_LEVELS.get(str(account.get("self_assessed_level") or ""))


async def set_goal(db, user_id: str, value: Any) -> Optional[int]:
    goal = valid_goal(value)
    if goal is None:
        return None
    await db.users.update_one({"user_id": user_id}, {"$set": {GOAL_FIELD: goal}})
    return goal
