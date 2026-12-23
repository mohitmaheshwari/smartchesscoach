"""The coach's reading changes the objectives (9C phase 2, open question 4).

Decided by the coordinator, 17 Dec, as the smallest version, for the S11
journey (chessguru_tasks/FOUNDATION/m9/9G_journey_brief.md, Mohit's
correction 3: "Let the student explain a decision, and demonstrate how that
explanation changes the coach's understanding"). One component, two inputs:

(a) New games: `read_new_games`. What the NEW games show, from their own
    moves (move_observations: the misses in each new game, the worst per
    topic per game), read against what the coach already has (Mohit, 17 Dec:
    "compare them with previous observations, lessons and student
    explanations; recognize improvement as well as recurring difficulties;
    update its understanding without unnecessarily changing the current
    training objective. New games should enrich the coaching relationship,
    not restart it"):
      - what KIND of gap a miss is: on a topic he was taught (a lesson done,
        or answered right alone or with help: answer_memory.idea_state) it is
        "knows it, did not use it" (does_not_apply); never taught, it is
        does_not_notice; when he explained a miss on that topic before
        ("I did not see it", or "the clock" with his clock record backing it
        on the new move), the new miss is read with that explanation;
      - a suspected objective gets the new moves as evidence, and its kind
        follows the reading (never a does_not_know one: its checking items
        decide); a seen one is left alone (only games and answers make an
        objective seen, and they already have); with none, a SUSPECTED
        objective is proposed (proposed_by "ai_reading"; the writer refuses
        anything else) when the topic is the coach file's top habit, or the
        new games show it in at least NEW_CONCERN_MIN_GAMES of them (the
        same bar as Home's "new concern"). A dropped one comes back only on
        moves from games analysed after it was dropped;
      - improvement: a chance the new games handled (the watch's own chance
        rules, independent games only) goes on that objective as progress
        (coaching_objective.add_evidence, field "progress").
    It never changes the lead or the plan step: a proposal is suspected with
    no checking items and no lead mark, a kind changes only on a suspected
    objective, and progress is a record. Every write dedupes, so reading the
    same game twice writes nothing more. Only games PLAYED in the last
    READ_WINDOW_DAYS are read, whoever asks: a rebuild that re-analyses years
    of old games, or a first import of 60 old ones, must not read as new
    games (coordinator, 17 Dec: that would be the restart Mohit ruled out).
    It runs when the worker finishes a game's FIRST analysis
    (`read_after_analysis`, see `skip_reason`) and again when a conversation
    opens (next_conversation, the backstop). Code, not a model: it reads stored
    analysis and events and decides nothing new.

(b) His explanation of a move: `read_explanation`. The Home talk already
    reads his typed words on the board (said_on_board) and keeps the answer
    code in coach memory (coaching_relationship.home_answered). This reads
    the same answer for what it says about the GAP:
      "I saw it but had 40 seconds"  -> clock: the objective on that move is
          not a knowledge gap, so its kind moves to does_not_apply, and the
          move is evidence for his clock objective (proposed as suspected
          when he has none);
      "I didn't see it"              -> did_not_see: the kind stays; the move
          is added as evidence.
    When the move's stored clock had time left, "the clock" is not believed
    over the record (S11 journey: "40 seconds" with 319 on the clock): the
    kind stays and nothing goes to the clock objective; the talk says so
    gently (home_two_student.follow_up).
    Words a code cannot settle may be read by a model, which only returns
    one of the codes above (it writes no chess and no words for him).

Every write goes through coaching_objective (write_objective, add_evidence,
change_kind). A refused proposal is logged, never shown. Never raises.
`now` is a parameter everywhere, so the journey can run it on its own clock.
"""
from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, Dict, Iterable, List, Mapping, Optional

from services import coaching_objective as co

logger = logging.getLogger(__name__)

PROPOSER = "ai_reading"
# (a) runs on the product path only when this is on. The code default is off;
# docker-compose passes it on for the backend and the workers (Mohit, 17 Dec,
# via the coordinator: "switch it on in R148").
AI_READING_FLAG = "OBJECTIVES_AI_READING_ENABLED"
# Only games PLAYED this recently are new games (the same window Home carries
# unspoken misses over: coaching_relationship.MISS_CARRY_DAYS). The worker
# reads the finished game with his other games played in it, at most
# READ_GAMES_MOST, so the new-concern bar sees more than the one new game.
READ_WINDOW_DAYS = 7
READ_GAMES_MOST = 30


def ai_reading_enabled() -> bool:
    import os

    return os.environ.get(AI_READING_FLAG, "").strip().lower() in ("1", "true", "yes", "on")
EXPLAIN_CODES = ("clock", "did_not_see", "miscalculated")
CLOCK_TOPIC = "time_management"
# The Home talk's own answer codes (home_two_student.CLOCK_CHOICES, the
# follow-up's "time", said_on_board's "missed"). "I did not see it" is the
# talk's own list, home_two_student.DID_NOT_SEE_IDS (read in
# explanation_code): it holds "missed_threat", "I did not see their queen
# was attacking my rook", which a copy here missed.
_CLOCK_ANSWERS = ("time", "clock_low", "clock_fast")
_MISSED_ANSWERS = ("missed",)
# "I saw it could be taken, but went ahead" / "I thought about <best>, but
# chose <move>" / "I saw it, but I judged it wrong" (home_two_student's danger,
# extra and follow-up choices): he saw it and judged it wrong. Typed words say
# the same through _MISJUDGED below (9G-R148 gate, 18 Dec: "I saw it but worked
# it out wrong" was read as nothing, so the practice never changed).
_MISCALC_ANSWERS = ("saw", "considered", "saw_misjudged")
# His own words that say he saw it and got the sum wrong. Plain forms only, so
# they work with no model at all; anything else goes to the model. Read after
# the clock pair ("I saw it but had 40 seconds" is the clock).
_MISJUDGED = re.compile(
    r"\bworked (?:it|that|this|the line|it all) out wrong"
    r"|\b(?:calculated|counted|judged|read|worked out) (?:it |that |this |the line |the position )?"
    r"(?:wrong|wrongly|badly|incorrectly)"
    r"|\bmis(?:calculat|judg|read|count)\w*"
    r"|\bgot the (?:line|sum|calculation|maths?|math) wrong"
    r"|\b(?:i|we)\s+saw (?:it|that|this|the threat|the danger|the attack|their [a-z]+)?\s*,?\s*but\b",
    re.I)
# What an explanation says the gap is (Mohit, 17 Dec: keep the objective,
# change the teaching method). Clock moves the kind as before.
_KIND_OF_CODE = {"did_not_see": "does_not_notice", "miscalculated": "does_not_apply"}
# "I saw it", "I knew", "I noticed it" with a clock word: he saw it, the
# clock beat him. said_on_board reads "I saw the check" as a claim about a
# check, so this pair is read first.
_SAW = re.compile(r"\b(?:i|we)\s+(?:saw|knew|noticed|could see)\b|\bsaw (?:it|that|this)\b", re.I)
_TIME = re.compile(r"\btime\b|\bclock\b|\brush|\bhurr|\bseconds?\b|\bblitz\b|\bflag", re.I)
# Kinds that "I saw it but the clock" says it is not: he knew and he noticed.
_NOT_THESE_AFTER_CLOCK = ("does_not_know", "does_not_notice")
# The kinds the games may move a suspected objective between. does_not_know is
# decided by its checking items (coaching_objective.answer_voted), never here.
_GAME_KINDS = ("does_not_notice", "does_not_apply")
# answer_memory states that say he was taught the idea: right alone, right
# with help, done alone then slipped, or already found in his games.
_TAUGHT_STATES = ("solid_alone", "with_help", "slipped", "used_in_games")


def said_he_saw(said: Optional[str]) -> bool:
    """His words say he saw it ("I saw it", "I knew")."""
    return bool(said and _SAW.search(str(said)))


def said_misjudged(said: Optional[str]) -> bool:
    """His words say he saw it and judged it wrong ("I saw it but worked it
    out wrong"), and not that the clock beat him."""
    words = str(said or "")
    return bool(words and _MISJUDGED.search(words)
                and not (_SAW.search(words) and _TIME.search(words)))


def explanation_code(answer: Optional[str], said: Optional[str]) -> Optional[str]:
    """Pure: clock / did_not_see / miscalculated / None, from the talk's
    answer code and his own words."""
    words = str(said or "")
    if words and _SAW.search(words) and _TIME.search(words):
        return "clock"
    if said_misjudged(words):
        return "miscalculated"
    code = str(answer or "")
    if code in _CLOCK_ANSWERS:
        return "clock"
    from services.home_two_student import DID_NOT_SEE_IDS

    if code in _MISSED_ANSWERS or code in DID_NOT_SEE_IDS:
        return "did_not_see"
    if code in _MISCALC_ANSWERS:
        return "miscalculated"
    return None


# A small model is enough for one word out of four.
EXPLAIN_MODEL = "claude-haiku-4-5"
# With no Anthropic key, the small model the rest of the app answers with
# (coach_chat.FAST_MODEL reads the same variable). Prod may have no Anthropic
# key (not checked), and the explanation must still be read (9G-R148 gate).
EXPLAIN_FALLBACK_MODEL_ENV = "COACH_CHAT_FAST_MODEL"
_LLM_SYSTEM = (
    "A chess student explains why they played a move. Answer with ONE word only:\n"
    "clock - they saw the right idea but had no time, or rushed because of the clock;\n"
    "did_not_see - they did not see the danger or the idea at all;\n"
    "miscalculated - they saw the danger or the idea, but worked out or judged what "
    "happens next wrongly;\n"
    "other - anything else, or you cannot tell.\n"
    "Do not explain. Do not write any chess.")


def explain_model() -> Optional[str]:
    """The model that reads an explanation, or None when no key is set. A
    blank key is no model: the client would still send the words."""
    import os

    if os.environ.get("ANTHROPIC_API_KEY", "").strip():
        return EXPLAIN_MODEL
    if os.environ.get("OPENAI_API_KEY", "").strip():
        return os.environ.get(EXPLAIN_FALLBACK_MODEL_ENV, "").strip() or "gpt-4o-mini"
    return None


async def llm_explanation_code(said: str) -> Optional[str]:
    """A model reads the English and returns one code, or None. It never
    writes the student's words or any chess."""
    model = explain_model()
    if not model:
        # No model configured (a test, a local copy): code only.
        return None
    try:
        from llm_service import call_llm

        out = (await call_llm(_LLM_SYSTEM, str(said)[:500], model=model, max_tokens=5) or ""
               ).strip().lower()
    except Exception as exc:                                    # noqa: BLE001
        logger.info("explanation not read by the model: %s", exc)
        return None
    word = re.sub(r"[^a-z_]", "", out.split()[0]) if out.split() else ""
    return word if word in EXPLAIN_CODES else None


def _move_evidence(game_id: Any, ply: Any) -> Dict[str, str]:
    """The talk's move as coach memory names it (a ply); the writer turns it
    into the one id form (coaching_objective.normal_move_refs)."""
    return {"kind": "game_move", "id": f"{game_id}:{ply}"}


async def _clock_backs(db, user_id: str, move_id: str) -> Optional[bool]:
    """Does the move's stored clock back "I had no time"
    (home_two_student.clock_backs_time)? None when the move or its clock is
    not stored. One indexed read."""
    from services.home_two_student import clock_backs_time

    mv = co.parse_move_id(move_id)
    if not mv:
        return None
    row = await db.move_observations.find_one(
        {"user_id": user_id, "game_id": mv["game_id"], "move_number": mv["move_number"], "color": mv["color"]},
        {"_id": 0, "time_left_seconds": 1, "time_flag": 1})
    if not row:
        return None
    return clock_backs_time({"left": row.get("time_left_seconds"), "flag": row.get("time_flag")})


async def _objective_docs(db, user_id: str) -> List[Dict[str, Any]]:
    from services import coaching_relationship as cr

    return await db[cr.COLLECTION].find(
        {"user_id": user_id, "objective_plan": {"$exists": True}},
        {"_id": 0, "topic_key": 1, "events": 1, "objective_plan": 1, "objective_words": 1}
    ).to_list(length=co_topics_read())


def co_topics_read() -> int:
    from services.daily_plan import OBJECTIVE_TOPICS_READ

    return OBJECTIVE_TOPICS_READ


async def _propose(db, user_id: str, topic_key: str, *, strand: str, kind: str, title: str,
                   what_to_do: str, evidence: List[Dict[str, str]], now: datetime,
                   log: Dict[str, List[Any]], reading: Optional[str] = None) -> None:
    # The current lesson is read first (docs/coach_keeps_its_lesson_scope.md).
    # A suspected concern beside it is still written: it is the coach's memory
    # of a possible new problem, never a lesson (no lead flag, so it cannot
    # lead; a detector topic gives the day card's picker nothing), and it is
    # the evidence a later "bigger problem" rule needs. Logged as behind it.
    lesson = co.held_by_lesson(await _objective_docs(db, user_id), topic_key, strand)
    if lesson:
        log["behind_lesson"].append({"topic_key": topic_key, "lesson": lesson.get("topic_key")})
    try:
        await co.write_objective(db, user_id, topic_key, strand=strand, status="suspected", kind=kind,
                                 words={"title": title, "what_to_do": what_to_do},
                                 proposed_by=PROPOSER, evidence=evidence, reading=reading, now=now)
        log["proposed"].append(topic_key)
    except co.ObjectiveRefused as exc:
        # Logged, never shown: a refused reading is not something to tell him.
        logger.info("objective proposal refused for %s on %s: %s", user_id, topic_key, exc)
        log["refused"].append({"topic_key": topic_key, "why": str(exc)})


def taught(topic_key: str, topics: List[Mapping[str, Any]]) -> bool:
    """Was he taught this topic's idea? A lesson on it completed, or its idea
    answered right alone or with help (answer_memory.idea_state over the
    topic and the lessons that teach it). Stored events only."""
    from services import answer_memory as am
    from services import coaching_relationship as cr

    keys = {topic_key, *cr.lessons_for(topic_key)}
    if any(ev.get("type") == "practice_completed"
           for d in topics if d.get("topic_key") in keys for ev in d.get("events") or []):
        return True
    try:
        return am.idea_state(topic_key, topics)["state"] in _TAUGHT_STATES
    except Exception:                                           # noqa: BLE001
        logger.warning("learning state not read for %s", topic_key, exc_info=True)
        return False


def explained_before(topic_key: str, topics: List[Mapping[str, Any]]) -> Optional[str]:
    """His newest explanation of a miss on this topic: clock / did_not_see /
    None. From the stored events: a Home answer code (responded), or the kind
    an explanation already changed (an objective event from "explanation")."""
    doc = next((d for d in topics if d.get("topic_key") == topic_key), None)
    for ev in reversed(list((doc or {}).get("events") or [])):
        if ev.get("type") == "responded" and ev.get("answer"):
            code = explanation_code(ev.get("answer"), None)
            if code:
                return code
        if ev.get("surface") == "explanation" and ev.get("kind") == "does_not_apply":
            return "clock"
    return None


def _dropped_at(doc: Optional[Mapping[str, Any]]) -> Optional[datetime]:
    for ev in reversed(list((doc or {}).get("events") or [])):
        if ev.get("type") == "objective_dropped":
            return _aware(ev.get("at"))
    return None


def _aware(t: Any) -> Optional[datetime]:
    if not isinstance(t, datetime):
        return None
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


async def _read_kind(db, user_id: str, topic: str, moves: List[Mapping[str, Any]],
                     topics: List[Mapping[str, Any]]) -> tuple:
    """(kind, why, clock moves): what kind of gap these new misses are."""
    said = explained_before(topic, topics)
    if said == "did_not_see":
        return "does_not_notice", "explained_did_not_see", []
    if said == "clock":
        backed = [m for m in moves if await _clock_backs(db, user_id, m["id"]) is True]
        if backed:
            return "does_not_apply", "explained_clock", backed
    if taught(topic, topics):
        return "does_not_apply", "taught", []
    return "does_not_notice", "never_taught", []


async def read_for_visit(db, user_id: str, now: datetime, new_ids: Iterable[Any]) -> Optional[Dict[str, List[Any]]]:
    """His visit (coaching_relationship.next_conversation): his one first
    reading if it never ran, then the games new since his last visit --
    unless the first reading is waiting for his games, which it will read
    itself. Returns the first reading's result. Never raises."""
    first = await first_reading(db, user_id, now=now)
    new = sorted(str(g) for g in new_ids or ())
    if new and not (first or {}).get("waiting"):
        await read_new_games(db, user_id, now=now, game_ids=new)
    return first


def _empty_log() -> Dict[str, List[Any]]:
    return {"proposed": [], "evidence_added": [], "left_alone": [], "refused": [],
            "not_enough": [], "kind_changed": [], "read_as": [], "progress_added": [], "on_lead": [],
            "history_keeps": [], "behind_lesson": []}


async def read_new_games(db, user_id: str, now: Optional[datetime] = None,
                         game_ids: Optional[Iterable[Any]] = None) -> Dict[str, List[Any]]:
    """(a) After new games are analysed. `game_ids`: the games to read (the
    worker's recent games, or next_conversation's games new since his last
    visit); only those PLAYED in the last READ_WINDOW_DAYS are read. Returns
    what it did: {"proposed", "evidence_added", "left_alone", "refused",
    "not_enough", "kind_changed", "read_as", "progress_added"}."""
    now = now or datetime.now(timezone.utc)
    log = _empty_log()
    try:
        wanted = await played_recently(db, user_id, game_ids or (), now)
        by_topic, analysed = await new_game_moves(db, user_id, wanted)
        await _read_misses(db, user_id, now, by_topic, log, analysed=analysed)
        await _progress(db, user_id, await _topics(db, user_id), wanted, log)
    except Exception:                                           # noqa: BLE001
        logger.exception("new games not read into objectives for %s", user_id)
    return log


async def _topics(db, user_id: str) -> List[Dict[str, Any]]:
    from services import coaching_relationship as cr

    return await cr.read_topics(db, user_id)


async def _read_misses(db, user_id: str, now: datetime, by_topic: Mapping[str, List[Mapping[str, Any]]],
                       log: Dict[str, List[Any]], *, analysed: int = 0,
                       history: Optional[tuple] = None) -> None:
    """The compare, for each topic the games show a miss on (shared by the
    new-games reading and the first reading). `history`: (games, rows) of the
    first reading, whose bar is a rate (`_needs_by_rate`), not a game count."""
    from services import coaching_relationship as cr

    if not by_topic:
        return
    topics = await _topics(db, user_id)
    from services.player_coach_file import read_student

    habit = (await read_student(db, user_id) or {}).get("habit") or {}
    habit_topic = str(habit.get("practice_key") or habit.get("kind") or "")
    held: Optional[List[str]] = None
    past: Optional[tuple] = None
    for topic, moves in by_topic.items():
        doc = next((d for d in topics if d.get("topic_key") == topic), None)
        obj = co.objective_of(doc or {})
        if obj and obj["status"] == "seen":
            log["left_alone"].append(topic)
            continue
        # New games are compared with what came before (Mohit, 17 Dec:
        # "compare them with previous observations"). On a topic the rate can
        # decide, the same rule as the first reading, over his history with
        # the new games in it: two misses in two games are not a new concern
        # when his rate is still fine (S11: 3% over 209 chances).
        rate = None
        if history is None and _rate_decides(topic):
            if past is None:
                past = await _history(db, user_id)
            rate = _rate_verdict(topic, *past)
            if rate == _HABIT_KEEPS:
                log["history_keeps"].append({"topic_key": topic, "moves": len(moves)})
                continue
        kind, why, clock_moves = await _read_kind(db, user_id, topic, moves, topics)
        log["read_as"].append({"topic_key": topic, "kind": kind, "why": why})
        await _clock_evidence(db, user_id, topics, clock_moves, log)
        evidence = [{"kind": "game_move", "id": m["id"]} for m in moves]
        if obj and obj["status"] == "suspected":
            added = await co.add_evidence(db, user_id, topic, evidence)
            if added:
                log["evidence_added"].append({"topic_key": topic, "added": added})
            if obj.get("kind") in _GAME_KINDS and obj.get("kind") != kind \
                    and await co.change_kind(db, user_id, topic, kind, surface="ai_reading", now=now):
                log["kind_changed"].append({"topic_key": topic, "from": obj.get("kind"), "to": kind})
            continue
        if obj and obj["status"] == "dropped":
            moves = await _after(db, user_id, moves, _dropped_at(doc))
            evidence = [{"kind": "game_move", "id": m["id"]} for m in moves]
            if not moves:
                log["not_enough"].append({"topic_key": topic, "games": 0, "dropped": True})
                continue
        # F3 (loop check, 17 Dec): never a second objective on the topic the
        # lead or this week's plan step is already about. The moves go to the
        # stored objective that holds it, if there is one.
        if held is None:
            held = await _held_topics(db, user_id, topics)
        holder = next((h for h in held if cr.same_topic(topic, h)), None)
        if holder:
            stored = next((d for d in topics if cr.same_topic(d.get("topic_key"), holder)
                           and (co.objective_of(d) or {}).get("status") in ("suspected", "seen")), None)
            added = 0
            if stored and (co.objective_of(stored) or {}).get("status") == "suspected":
                added = await co.add_evidence(db, user_id, stored["topic_key"], evidence)
                if added:
                    log["evidence_added"].append({"topic_key": stored["topic_key"], "added": added})
            log["on_lead"].append({"topic_key": topic, "held_by": holder, "moves": len(evidence),
                                   "added": added})
            continue
        # F2 (loop check): the topic's own title, never a borrowed habit label
        # ("Missing checkmates" on an endgame topic). No title, no proposal.
        title = co.objective_title(topic)
        if not title:
            log["refused"].append({"topic_key": topic, "why": "no title of its own"})
            continue
        is_habit = bool(habit_topic) and cr.same_topic(topic, habit_topic)
        games = {m["game_id"] for m in moves}
        if history is not None:
            if not is_habit and not _needs_by_rate(topic, *history):
                log["not_enough"].append({"topic_key": topic, "games": len(games), "bar": "rate"})
                continue
        elif not is_habit and rate != _HABIT_NEEDS and (len(games) < cr.NEW_CONCERN_MIN_GAMES
                                                        or analysed < cr.NEW_CONCERN_MIN_HISTORY):
            log["not_enough"].append({"topic_key": topic, "games": len(games)})
            continue
        await _propose(db, user_id, topic, strand="repair", kind=kind, title=title,
                       what_to_do=str(habit.get("rule") or "") if is_habit else "",
                       evidence=evidence, now=now, log=log,
                       reading="first" if history is not None else None)


async def _held_topics(db, user_id: str, topics: List[Mapping[str, Any]]) -> List[str]:
    """The topics already being worked on: the week's lead
    (coaching_objective.choose_lead, as the day card reads it; today's
    answer when he has no stored objective) and this week's plan step
    (the coach file's step marked this_week, home_three.plan_step_topic)."""
    from services.home_three import plan_step_topic
    from services.player_coach_file import COLLECTION as FILES

    out: List[str] = []
    try:
        today = await co.active_objective(db, user_id)
        lead, _ = co.choose_lead(today, topics, datetime.now(timezone.utc))
        if (lead or {}).get("topic_key"):
            out.append(str(lead["topic_key"]))
    except Exception:                                           # noqa: BLE001
        logger.exception("lead unread for %s", user_id)
    file = await db[FILES].find_one({"user_id": user_id}, {"_id": 0, "plan.steps": 1}) or {}
    for step in (file.get("plan") or {}).get("steps") or []:
        if step.get("this_week"):
            topic = plan_step_topic(step.get("key"))
            if topic:
                out.append(topic)
    return out


_HABIT_NEEDS, _HABIT_KEEPS = "needs", "keeps"          # curriculum_map.HABIT_NEEDS / HABIT_KEEPS


def _rate_decides(topic: str) -> bool:
    """A topic the calibrated rate may decide: the chance of a habit whose
    count is Plan grade (curriculum_map.games_may_decide)."""
    from services import curriculum_map as cm

    habit = next((h for h, t in cm.HABIT_CHANCE_TOPIC.items() if t == topic), None)
    return bool(habit) and cm.games_may_decide(habit)


def _rate_verdict(topic: str, games: List[Mapping[str, Any]], rows: List[Mapping[str, Any]]) -> Optional[str]:
    """needs / keeps / cannot_tell over these games, or None (no rate)."""
    from services import curriculum_map as cm
    from services.player_coach_plan import rating_band_of

    habit = next((h for h, t in cm.HABIT_CHANCE_TOPIC.items() if t == topic), None)
    if not habit or not games:
        return None
    return cm._games_say(habit, cm.habit_chances(games, rows).get(habit), len(games), rating_band_of(games))


def _needs_by_rate(topic: str, games: List[Mapping[str, Any]], rows: List[Mapping[str, Any]]) -> bool:
    """Over his history, does the calibrated drill rule say he needs this?
    The curriculum's own decision (curriculum_map._games_say: Mohit's 25% bar
    or worse than his level, MIN_CHANCES chances, and only where the
    detector-quality gate lets games decide; his band as the day card reads
    it), on the habit whose chance is
    this topic (HABIT_CHANCE_TOPIC). A topic with no calibrated rate is never
    proposed from history: two misses in sixty games are not a weakness."""
    from services import curriculum_map as cm
    from services.player_coach_plan import rating_band_of

    habit = next((h for h, t in cm.HABIT_CHANCE_TOPIC.items() if t == topic), None)
    if not habit:
        return False
    counts = cm.habit_chances(games, rows).get(habit)
    # His band from the same games, as the day card's habit evidence reads it
    # (daily_plan.habit_evidence; None = the pooled peer rate).
    return cm._games_say(habit, counts, len(games), rating_band_of(games)) == cm.HABIT_NEEDS


async def _clock_evidence(db, user_id: str, topics: List[Mapping[str, Any]],
                          moves: List[Mapping[str, Any]], log: Dict[str, List[Any]]) -> None:
    """Misses his clock record backs, after he said "the clock" on this topic:
    evidence for his clock objective when he has one. Nothing is proposed
    from a game alone (his own words propose it: read_explanation)."""
    if not moves:
        return
    doc = next((d for d in topics if d.get("topic_key") == CLOCK_TOPIC), None)
    clock = co.objective_of(doc or {})
    if not clock or clock["status"] == "dropped":
        return
    added = await co.add_evidence(db, user_id, CLOCK_TOPIC,
                                  [{"kind": "game_move", "id": m["id"]} for m in moves])
    if added:
        log["evidence_added"].append({"topic_key": CLOCK_TOPIC, "added": added})


async def _after(db, user_id: str, moves: List[Mapping[str, Any]],
                 since: Optional[datetime]) -> List[Mapping[str, Any]]:
    """The moves from games analysed after `since` (a dropped objective's
    drop): it comes back only on what the games showed later."""
    if since is None:
        return list(moves)
    ids = sorted({m["game_id"] for m in moves})
    rows = await db.games.find({"user_id": user_id, "game_id": {"$in": ids}},
                               {"_id": 0, "game_id": 1, "analyzed_at": 1}).to_list(None)
    later = {str(r["game_id"]) for r in rows if (_aware(r.get("analyzed_at")) or since) > since}
    return [m for m in moves if m["game_id"] in later]


async def _progress(db, user_id: str, topics: List[Mapping[str, Any]], wanted: List[str],
                    log: Dict[str, List[Any]]) -> None:
    """Improvement: for each objective he has (not dropped), the chances the
    new games handled, by the watch's own rules (coaching_relationship.chances,
    independent games only), go on the objective as progress, when the move
    itself was engine-sound (coaching_relationship._found_by_engine: graded,
    within FOUND_WITHIN_CP). A threat "answered" by a move that lost the
    game is not progress: the local worker run, 17 Dec, had Nxf7 (a 468
    centipawn blunder) as an answered threat. On a tactics topic the chance
    must be TAKEN (a proved winner played): the watch counts a skip that cost
    under half a pawn as handled, which is fair for a count but is not
    improvement (the same run: Rf1 skipped a proved free piece). Clock
    chances are per game, with no move to grade, so they are not counted."""
    from services import coaching_relationship as cr

    objs = [(d, co.objective_of(d)) for d in topics]
    objs = [(d, o) for d, o in objs if o and o["status"] != "dropped" and cr.chance_field_exists(o["topic_key"])
            and cr.counted_topic(o["topic_key"]) != CLOCK_TOPIC]
    if not objs or not wanted:
        return
    games, rows = await cr._recent_games_and_rows(db, user_id)
    games = [g for g in games if str(g.get("game_id")) in set(wanted)]
    if not games:
        return
    by_move = {(str(r.get("game_id")), str(r.get("ply") if r.get("ply") is not None else r.get("move_number"))): r
               for r in rows}
    # F1 (loop check, 17 Dec): only games analysed after the objective was
    # made. A proposal got 80 "progress" moves from the very games that
    # proposed it: that was his history, not improvement.
    analysed = {str(g.get("game_id")): _aware(g.get("analyzed_at")) for g in games}
    for doc, obj in objs:
        key = obj["topic_key"]
        since = _aware(obj.get("since"))
        later = {gid for gid, at in analysed.items() if since and at and at > since}
        handled = [c for c in cr.chances(key, games, rows, cr._clock_habit(key, doc))
                   if str(c.get("game_id")) in later
                   and c.get("independent") and c.get("outcome") == "handled"
                   and _progress_move(key, by_move.get((str(c["game_id"]), str(c.get("ply")))) or {})]
        refs = []
        for c in handled:
            rid = co.move_ref_id(c["game_id"], c.get("move_number"), _colour(games, c["game_id"])) \
                if c.get("move_number") is not None else f"{c['game_id']}:{c.get('ply')}"
            refs.append({"kind": "game_move", "id": rid})
        if refs:
            added = await co.add_evidence(db, user_id, key, refs, field="progress")
            if added:
                log["progress_added"].append({"topic_key": key, "added": added})


_TACTIC_KEYS = ("missed_tactic", "fork", "missed_fork", "skewer", "free_material")


def _progress_move(topic_key: str, row: Mapping[str, Any]) -> bool:
    """A handled chance that shows improvement: the move was engine-sound, and
    on a tactics topic it took the proved chance (an eligible motif that did
    not fire: the move played was one of its proved winners)."""
    from services import coaching_relationship as cr

    if not cr._found_by_engine(row):
        return False
    key = str(topic_key or "")
    if key in _TACTIC_KEYS or cr.counted_topic(key) == "missed_tactic":
        opp = row.get("tactic_opportunity") or {}
        return isinstance(opp, Mapping) and any(
            isinstance(v, Mapping) and v.get("eligible") and not v.get("fires") for v in opp.values())
    return True


def _colour(games: List[Mapping[str, Any]], game_id: Any) -> Optional[str]:
    return next((g.get("user_color") for g in games if str(g.get("game_id")) == str(game_id)), None)


# --------------------------------------------------------------------------
# The first reading (Mohit, 17 Dec: "Existing students: Historical games
# should still inform the initial student profile. The seven-day rule should
# apply only to ongoing coaching updates.")
# --------------------------------------------------------------------------
# The marker, on his user document: it exists for every student and no
# rebuild touches it. A topic document would be read as a topic by every
# reader of coach memory.
FIRST_READING_FIELD = "objectives_first_reading"


async def _history(db, user_id: str) -> tuple:
    """(games, rows): his analysed games on his own, newest first, in the
    coach file's behaviour window (player_coach_file.BEHAVIOUR_GAMES, what he
    is doing now; OPENING_GAMES is the lifetime opening read), and their move
    rows with the fields the compare and the chance rules read. Two bounded
    reads (the coach file reads the same games)."""
    from services import coaching_relationship as cr
    from services.player_coach_file import BEHAVIOUR_GAMES, dedupe_games
    from services.progress_two import COACH_PLATFORMS
    from services.standard_chess import without_variants

    # The PGN is read: the variant check and the duplicate check both need it.
    # user_rating: his band for the drill rule's peer rate (rating_band_of).
    found = await db.games.find({"user_id": user_id, "is_analyzed": True},
                                {**cr._GAME_FIELDS, "user_rating": 1}) \
        .sort("played_at_utc", -1).limit(BEHAVIOUR_GAMES + 8).to_list(None)
    games = [g for g in dedupe_games(without_variants(found))
             if g.get("platform") not in COACH_PLATFORMS][:BEHAVIOUR_GAMES]
    if not games:
        return [], []
    rows = await db.move_observations.find(
        {"user_id": user_id, "game_id": {"$in": [g["game_id"] for g in games]}},
        {**cr._CHANCE_FIELDS, "missed_pattern": 1, "time_left_seconds": 1, "time_flag": 1,
         # shows_the_king: the subtype and whether today's rule made it
         # (cognitive_gap_subtypes.king_label_is_backed reads it).
         "subtype": 1, "deriver_identity.dependencies.cognitive_gap_subtypes": 1}).to_list(None)
    colour = {str(g["game_id"]): g.get("user_color") for g in games}
    return games, [r for r in rows if r.get("color") in (None, colour.get(str(r.get("game_id"))))]


async def _analysis_waiting(db, user_id: str, finishing: Any = None) -> bool:
    """Games of his still waiting for analysis (other than the one finishing):
    an import or a rebuild in progress. The first reading waits for the
    whole history, or the first old game would be read alone and marked."""
    rows = await db.analysis_queue.find(
        {"user_id": user_id, "status": {"$in": ["pending", "processing"]}},
        {"_id": 0, "game_id": 1}).limit(3).to_list(None)
    return any(str(r.get("game_id")) != str(finishing or "") for r in rows)


async def first_reading(db, user_id: str, now: Optional[datetime] = None, *,
                        finishing_game: Any = None) -> Optional[Dict[str, List[Any]]]:
    """Once per student: with no objective at all (a dropped one counts) and
    no marker, read his analysed history through the same compare and the
    same writer as new games. Proposals are suspected, by ai_reading, tagged
    reading "first"; the bar is a rate over his history (_needs_by_rate) or
    the coach file's top habit. The marker is set before the reading (an
    atomic claim, so two callers never both read) and never removed: not a
    rebuild, a re-analysis or a later drop runs it again.
    Returns the reading's log, {"skipped": [why]} when it decided not to read
    and marked, {"waiting": [...]} while his games are still being analysed
    (nothing is read and nothing is marked), or None when there is nothing to
    do (switched off, marked, or no analysed game yet). Never raises."""
    if not ai_reading_enabled() or not user_id:
        return None
    from services import coaching_relationship as cr

    now = now or datetime.now(timezone.utc)
    try:
        # user_id is projected too: without it a student with no marker reads
        # back as {} -- the same as no student.
        user = await db.users.find_one({"user_id": user_id}, {"_id": 0, "user_id": 1, FIRST_READING_FIELD: 1})
        if not user or user.get(FIRST_READING_FIELD):
            return None
        has = await db[cr.COLLECTION].find(
            {"user_id": user_id, "objective_plan": {"$exists": True}}, {"_id": 0, "topic_key": 1}
        ).limit(1).to_list(None)
        if has:
            if await _claim(db, user_id, now, why="had_objectives"):
                return {"skipped": ["had_objectives"]}
            return None
        if await _analysis_waiting(db, user_id, finishing_game):
            # The new-games reading waits with it (read_new_games_or_wait):
            # an objective it made now would read as "had objectives" when
            # the last game lands, and his history would never be read
            # (CURRICULUM session, 17 Dec: S11, two games in one sync).
            return {"waiting": ["analysis_queue"]}
        games, rows = await _history(db, user_id)
        if not games:
            return None                    # nothing to read yet; his first games will be
        if not await _claim(db, user_id, now):
            return None
        log = _empty_log()
        await _read_misses(db, user_id, now, _worst_misses(games, rows), log, history=(games, rows))
        # No progress here: every objective it made is made now, and progress
        # counts only games analysed after an objective was made (F1).
        await db.users.update_one({"user_id": user_id}, {"$set": {
            f"{FIRST_READING_FIELD}.games": len(games), f"{FIRST_READING_FIELD}.proposed": log["proposed"]}})
        logger.info("first reading for %s: %s games, proposed %s", user_id, len(games), log["proposed"])
        return log
    except Exception:                                           # noqa: BLE001
        logger.exception("first reading failed for %s", user_id)
        return None


async def _claim(db, user_id: str, now: datetime, why: Optional[str] = None) -> bool:
    """Set the marker if it is not set yet. True when this call set it."""
    mark: Dict[str, Any] = {"at": now}
    if why:
        mark["skipped"] = why
    res = await db.users.update_one({"user_id": user_id, FIRST_READING_FIELD: None},
                                    {"$set": {FIRST_READING_FIELD: mark}})
    return getattr(res, "modified_count", 1) != 0


def played_at(game: Mapping[str, Any]) -> Optional[datetime]:
    """When the game was played: played_at_utc, else date_played (an ISO
    string on older imports)."""
    from services import coaching_relationship as cr

    return cr._when(game.get("played_at_utc")) or cr._when(game.get("played_at")) or cr._when(game.get("date_played"))


def played_in_window(game: Mapping[str, Any], now: datetime) -> bool:
    from datetime import timedelta

    when = played_at(game)
    # An hour ahead is allowed: a clock on another machine may run fast.
    return bool(when) and now - timedelta(days=READ_WINDOW_DAYS) <= when <= now + timedelta(hours=1)


async def played_recently(db, user_id: str, game_ids: Iterable[Any], now: datetime) -> List[str]:
    """The given games that were played in the last READ_WINDOW_DAYS, in the
    order given. One read by id."""
    ids = [str(g) for g in game_ids or ()]
    if not ids:
        return []
    rows = await db.games.find({"user_id": user_id, "game_id": {"$in": ids}},
                               {"_id": 0, "game_id": 1, "played_at_utc": 1, "played_at": 1,
                                "date_played": 1}).to_list(None)
    ok = {str(r.get("game_id")) for r in rows if played_in_window(r, now)}
    return [g for g in ids if g in ok]


def skip_reason(game: Optional[Mapping[str, Any]], job: Optional[Mapping[str, Any]],
                now: datetime) -> Optional[str]:
    """Why the worker does NOT read a finished game, or None to read it.
    `game` is the game as the job found it, BEFORE this analysis.
      reanalysis  the job says so (`reanalysis: True`,
                  scripts/reanalyze_all_games.py), or the game already had
                  `analyzed_at`: every finished analysis sets it and nothing
                  unsets it (routes/games.py re-queues with is_analyzed False
                  but leaves analyzed_at), so it marks a re-analysis whatever
                  queued it;
      old_game    played more than READ_WINDOW_DAYS ago (a first import of old
                  games, a backfill);
      no_date     no played date: cannot tell it is new."""
    if game is None:
        return "no_game"
    if (job or {}).get("reanalysis") or game.get("analyzed_at"):
        return "reanalysis"
    if not played_at(game):
        return "no_date"
    if not played_in_window(game, now):
        return "old_game"
    return None


async def recent_game_ids(db, user_id: str, now: datetime) -> List[str]:
    """His analysed games PLAYED in the last READ_WINDOW_DAYS, newest first,
    at most READ_GAMES_MOST. Two bounded reads: played_at_utc, and
    date_played for older imports that have no played_at_utc."""
    from datetime import timedelta

    since = now - timedelta(days=READ_WINDOW_DAYS)
    rows = await db.games.find(
        {"user_id": user_id, "is_analyzed": True, "played_at_utc": {"$gte": since}},
        {"_id": 0, "game_id": 1}).sort("played_at_utc", -1).limit(READ_GAMES_MOST).to_list(None)
    older = await db.games.find(
        {"user_id": user_id, "is_analyzed": True, "played_at_utc": None,
         "date_played": {"$gte": since.isoformat()}},
        {"_id": 0, "game_id": 1}).sort("date_played", -1).limit(READ_GAMES_MOST).to_list(None)
    out: List[str] = []
    for r in rows + older:
        gid = str(r.get("game_id") or "")
        if gid and gid not in out:
            out.append(gid)
    return out[:READ_GAMES_MOST]


async def read_after_analysis(db, user_id: str, game_id: Any, now: Optional[datetime] = None, *,
                              game: Optional[Mapping[str, Any]] = None,
                              job: Optional[Mapping[str, Any]] = None) -> Optional[Dict[str, List[Any]]]:
    """The worker's call, when a game finishes analysis: the coach reads it
    with his other recent games, with no page opened. `game`: the game as the
    job found it (before this analysis); `job`: the queue row. Only a first
    analysis of a game played in the last READ_WINDOW_DAYS is read
    (skip_reason); anything else returns {"skipped": [reason]}. First, his
    one first reading of history runs if it never has (first_reading: it
    waits until his games are all analysed); its log is under
    "first_reading". None when the reading is switched off. Never raises."""
    if not ai_reading_enabled() or not user_id:
        return None
    try:
        now = now or datetime.now(timezone.utc)
        first = await first_reading(db, user_id, now, finishing_game=game_id)
        why = "first_reading_waiting" if (first or {}).get("waiting") else skip_reason(game, job, now)
        if why:
            logger.info("game %s not read into objectives: %s", game_id, why)
            out: Dict[str, List[Any]] = {"skipped": [why]}
        else:
            ids = await recent_game_ids(db, user_id, now)
            if game_id and str(game_id) not in ids:
                ids.insert(0, str(game_id))
            out = await read_new_games(db, user_id, now=now, game_ids=ids)
        if first is not None:
            out["first_reading"] = [{k: v for k, v in first.items() if v}]
        return out
    except Exception:                                           # noqa: BLE001
        logger.exception("game %s not read into objectives for %s", game_id, user_id)
        return None


def read_after_analysis_sync(user_id: str, game_id: Any, *, game: Optional[Mapping[str, Any]] = None,
                             job: Optional[Mapping[str, Any]] = None,
                             sync_db: Any = None) -> Optional[Dict[str, List[Any]]]:
    """read_after_analysis from the worker's synchronous job, on its own
    client and loop (as the worker's other async steps do). `sync_db`: the
    worker's own connection, so a skipped game of a student whose first
    reading is done costs one read and no client (a rebuild of old games)."""
    if not ai_reading_enabled() or not user_id:
        return None
    why = skip_reason(game, job, datetime.now(timezone.utc))
    if why and sync_db is not None:
        user = sync_db.users.find_one({"user_id": user_id},
                                      {"_id": 0, "user_id": 1, FIRST_READING_FIELD: 1}) or {}
        if user.get(FIRST_READING_FIELD) or not user:
            return {"skipped": [why]}
    import asyncio
    import os

    from motor.motor_asyncio import AsyncIOMotorClient

    client = AsyncIOMotorClient(os.environ.get("MONGO_URL", "mongodb://localhost:27017"))
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(
            read_after_analysis(client[os.environ.get("DB_NAME", "chess_coach")], user_id, game_id,
                                game=game, job=job))
    finally:
        loop.close()
        client.close()


async def new_game_moves(db, user_id: str, game_ids: Iterable[Any]) -> tuple:
    """({topic: [move, ...]}, analysed games): the misses in the new games,
    the worst per topic per game, each {"id", "game_id", "cp_loss"}, newest
    game first. His own games only (progress_two.games_and_moves without the
    coach's games: a game at the coach's handicap is not his record). One
    bounded games read and one move_observations read."""
    from services.progress_two import games_and_moves

    wanted = {str(g) for g in game_ids}
    if not wanted:
        return {}, 0
    games, rows = await games_and_moves(db, user_id)
    return _worst_misses(games, rows, wanted), len(games)


KING_TOPIC = "king_safety"


def shows_the_king(row: Mapping[str, Any]) -> bool:
    """May this king_safety move be evidence for an objective?

    Only with a king subtype the board backs. classify_king_safety names one
    only when it can show the king (a mate allowed, a king walked in, an
    attack the engine's reply really makes -- king_threat_is_real -- a king
    left in the centre, a shelter pawn moved); otherwise the subtype is None.
    A row derived before king_threat_is_real keeps its old ignored_king_attack
    label and fails closed (cognitive_gap_subtypes.king_label_is_backed).

    R148 gate run 2: S11's first reading made a suspected king_safety
    objective with G-S11-09 m18 among its five moves, a stale row that was
    the student's own missed mate. Re-deriving that row leaves it king_safety
    with no subtype, so this reads it the same before and after the backfill.
    """
    from services.cognitive_gap_subtypes import king_label_is_backed

    return bool(row.get("subtype")) and king_label_is_backed(dict(row))


def _worst_misses(games: List[Mapping[str, Any]], rows: List[Mapping[str, Any]],
                  wanted: Optional[set] = None) -> Dict[str, List[Dict[str, Any]]]:
    """Pure: {topic: [move, ...]}, the worst miss per topic per game (of
    `wanted`, or every game given), newest game first."""
    from services import coaching_relationship as cr

    worst: Dict[tuple, Mapping[str, Any]] = {}
    for row in rows:
        gid = str(row.get("game_id"))
        topic = cr.counted_topic(row.get("missed_pattern"))
        if (wanted is not None and gid not in wanted) or not topic or not cr.valid_topic(topic):
            continue
        if topic == KING_TOPIC and not shows_the_king(row):
            continue
        k = (topic, gid)
        if k not in worst or (row.get("cp_loss") or 0) > (worst[k].get("cp_loss") or 0):
            worst[k] = row
    order = {str(g.get("game_id")): i for i, g in enumerate(games)}
    out: Dict[str, List[Dict[str, Any]]] = {}
    for (topic, gid), row in sorted(worst.items(), key=lambda kv: (order.get(kv[0][1], 99), kv[0][0])):
        rid = co.move_ref_id(gid, row.get("move_number"), row.get("color"))
        if rid:
            out.setdefault(topic, []).append({"id": rid, "game_id": gid, "cp_loss": row.get("cp_loss")})
    return out


async def read_explanation(db, user_id: str, topic_key: Optional[str], game_id: Any, ply: Any, *,
                           answer: Optional[str] = None, said: Optional[str] = None,
                           now: Optional[datetime] = None,
                           classify: Optional[Callable[[str], Awaitable[Optional[str]]]] = None
                           ) -> Dict[str, Any]:
    """(b) His explanation of one move. `topic_key`: the topic the move is
    talked about under; `answer`: the talk's answer code; `said`: his own
    words. `classify`: how words a code cannot settle are read (the model by
    default; None in a test means code only)."""
    from services import coaching_relationship as cr

    now = now or datetime.now(timezone.utc)
    out: Dict[str, Any] = {"code": None, "kind_changed": [], "evidence_added": [], "proposed": [],
                           "refused": [], "clock_record": None, "method_changed": []}
    try:
        code = explanation_code(answer, said)
        if code is None and str(said or "").strip() and classify is not None:
            code = await classify(str(said))
        out["code"] = code
        if code not in EXPLAIN_CODES:
            return out
        # The one id form (coaching_objective.move_ref_id): the talk's ply
        # and the stored move numbers name the same move.
        move = (await co.normal_move_refs(db, user_id, [_move_evidence(game_id, ply)]))[0]
        backs = None
        if code == "clock":
            backs = await _clock_backs(db, user_id, move["id"])
            out["clock_record"] = {True: "backs", False: "disagrees", None: "none"}[backs]
            if backs is False:
                # His clock had time left on this move: the record wins over
                # the words. The move still counts for what it is about, like
                # "I didn't see it"; nothing changes kind, nothing goes to the
                # clock, and the talk says so gently.
                code = "did_not_see"
        # The teaching method follows what he said (coaching_objective.
        # activity_of): not seeing it, or seeing it and judging it wrong. The
        # clock only when his clock record backs him; practice for it is not
        # built, so the card keeps its step and says why. A clock the record
        # disagrees with changes nothing, as before.
        method = "clock" if (code == "clock" and backs is True) else \
            (code if code in _KIND_OF_CODE and out["clock_record"] != "disagrees" else None)
        docs = await _objective_docs(db, user_id)
        ids = {}
        for d in docs:
            plan = d.get("objective_plan") or {}
            ids[d.get("topic_key")] = {r.get("id") for r in await co.normal_move_refs(
                db, user_id, plan.get("evidence") or [])}
        about = [d for d in docs if d.get("topic_key") == topic_key or move["id"] in ids.get(d.get("topic_key"), ())]
        for d in about:
            obj = co.objective_of(d)
            if not obj or obj["status"] == "dropped":
                continue
            key = obj["topic_key"]
            if code == "clock" and obj.get("kind") in _NOT_THESE_AFTER_CLOCK:
                if await co.change_kind(db, user_id, key, "does_not_apply", surface="explanation", now=now):
                    out["kind_changed"].append({"topic_key": key, "from": obj.get("kind"), "to": "does_not_apply"})
            to = _KIND_OF_CODE.get(method or "")
            # A suspected does_not_know objective is decided by its checking
            # items (answer_voted), never by words.
            if to and (obj["status"] == "seen" or obj.get("kind") in _GAME_KINDS):
                if await co.change_kind(db, user_id, key, to, surface="explanation", now=now):
                    out["kind_changed"].append({"topic_key": key, "from": obj.get("kind"), "to": to})
            if method and await co.set_method(db, user_id, key, method, now=now):
                out["method_changed"].append({"topic_key": key, "method": method})
            if obj["status"] == "suspected" and await co.add_evidence(db, user_id, key, [move]):
                out["evidence_added"].append(key)
        if method and topic_key and not any(
                cr.same_topic(d.get("topic_key"), topic_key)
                and (co.objective_of(d) or {}).get("status") in ("suspected", "seen") for d in docs):
            # The lead with no stored objective (it comes from focus; S11):
            # his explanation still changes how it is taught. Kept on the
            # topic's own coach-memory document; the lead stays.
            today = await co.active_objective(db, user_id)
            if today and cr.same_topic(topic_key, today.get("topic_key")) \
                    and await co.set_lead_method(db, user_id, topic_key, method, now=now):
                out["method_changed"].append({"topic_key": topic_key, "method": method, "on": "lead"})
        if code == "clock":
            clock = next((co.objective_of(d) for d in docs if d.get("topic_key") == CLOCK_TOPIC), None)
            if clock and clock["status"] != "dropped":
                if await co.add_evidence(db, user_id, CLOCK_TOPIC, [move]):
                    out["evidence_added"].append(CLOCK_TOPIC)
            else:
                log = {"proposed": [], "refused": []}
                await _propose(db, user_id, CLOCK_TOPIC, strand="repair", kind="does_not_apply",
                               title=co.objective_title(CLOCK_TOPIC) or "Using your clock",
                               what_to_do="", evidence=[move], now=now, log=log)
                out["proposed"] += log["proposed"]
                out["refused"] += log["refused"]
    except Exception:                                           # noqa: BLE001
        logger.exception("explanation not read into objectives for %s", user_id)
    return out
