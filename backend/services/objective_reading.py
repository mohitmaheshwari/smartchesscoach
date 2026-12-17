"""The coach's reading changes the objectives (9C phase 2, open question 4).

Decided by the coordinator, 17 Dec, as the smallest version, for the S11
journey (chessguru_tasks/FOUNDATION/m9/9G_journey_brief.md, Mohit's
correction 3: "Let the student explain a decision, and demonstrate how that
explanation changes the coach's understanding"). One component, two inputs:

(a) New games: `read_new_games`. The coach file's game read
    (player_coach_file.read_student) names the habit his recent games show,
    with its moments. When no objective holds that habit's topic, it is
    proposed as SUSPECTED (proposed_by "ai_reading"; the writer refuses
    anything else). When a suspected one holds it, the new moments are added
    as evidence. A seen one is left alone: only games and answers make an
    objective seen, and they already have. The game read is code, not a
    model: it reads stored analysis and decides nothing new.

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
from typing import Any, Awaitable, Callable, Dict, List, Mapping, Optional

from services import coaching_objective as co

logger = logging.getLogger(__name__)

PROPOSER = "ai_reading"
# (a) runs on the product path only when this is on. OFF by default: the
# signed 9C scope keeps "the AI proposing objectives on production" out
# until phase 1 is proven (coordinator, 17 Dec: a flag, off; the S11 journey
# turns it on locally).
AI_READING_FLAG = "OBJECTIVES_AI_READING_ENABLED"


def ai_reading_enabled() -> bool:
    import os

    return os.environ.get(AI_READING_FLAG, "").strip().lower() in ("1", "true", "yes", "on")
EXPLAIN_CODES = ("clock", "did_not_see")
CLOCK_TOPIC = "time_management"
# The Home talk's own answer codes (home_two_student.CLOCK_CHOICES, the
# follow-up's "time", said_on_board's "missed").
_CLOCK_ANSWERS = ("time", "clock_low", "clock_fast")
_MISSED_ANSWERS = ("missed",)
# "I saw it", "I knew", "I noticed it" with a clock word: he saw it, the
# clock beat him. said_on_board reads "I saw the check" as a claim about a
# check, so this pair is read first.
_SAW = re.compile(r"\b(?:i|we)\s+(?:saw|knew|noticed|could see)\b|\bsaw (?:it|that|this)\b", re.I)
_TIME = re.compile(r"\btime\b|\bclock\b|\brush|\bhurr|\bseconds?\b|\bblitz\b|\bflag", re.I)
# Kinds that "I saw it but the clock" says it is not: he knew and he noticed.
_NOT_THESE_AFTER_CLOCK = ("does_not_know", "does_not_notice")


def explanation_code(answer: Optional[str], said: Optional[str]) -> Optional[str]:
    """Pure: clock / did_not_see / None, from the talk's answer code and his
    own words."""
    words = str(said or "")
    if words and _SAW.search(words) and _TIME.search(words):
        return "clock"
    code = str(answer or "")
    if code in _CLOCK_ANSWERS:
        return "clock"
    if code in _MISSED_ANSWERS:
        return "did_not_see"
    return None


# A small model is enough for one word out of three.
EXPLAIN_MODEL = "claude-haiku-4-5"
_LLM_SYSTEM = (
    "A chess student explains why they played a move. Answer with ONE word only:\n"
    "clock - they saw the right idea but had no time, or rushed because of the clock;\n"
    "did_not_see - they did not see the danger or the idea at all;\n"
    "other - anything else, or you cannot tell.\n"
    "Do not explain. Do not write any chess.")


async def llm_explanation_code(said: str) -> Optional[str]:
    """A model reads the English and returns one code, or None. It never
    writes the student's words or any chess."""
    import os

    if not os.environ.get("ANTHROPIC_API_KEY", "").strip():
        # No model configured (a test, a local copy): code only.
        return None
    try:
        from llm_service import call_llm

        out = (await call_llm(_LLM_SYSTEM, str(said)[:500], model=EXPLAIN_MODEL, max_tokens=5) or ""
               ).strip().lower()
    except Exception as exc:                                    # noqa: BLE001
        logger.info("explanation not read by the model: %s", exc)
        return None
    word = re.sub(r"[^a-z_]", "", out.split()[0]) if out.split() else ""
    return word if word in EXPLAIN_CODES else None


def _move_evidence(game_id: Any, ply: Any) -> Dict[str, str]:
    return {"kind": "game_move", "id": f"{game_id}:{ply}"}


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
                   log: Dict[str, List[Any]]) -> None:
    try:
        await co.write_objective(db, user_id, topic_key, strand=strand, status="suspected", kind=kind,
                                 words={"title": title, "what_to_do": what_to_do},
                                 proposed_by=PROPOSER, evidence=evidence, now=now)
        log["proposed"].append(topic_key)
    except co.ObjectiveRefused as exc:
        # Logged, never shown: a refused reading is not something to tell him.
        logger.info("objective proposal refused for %s on %s: %s", user_id, topic_key, exc)
        log["refused"].append({"topic_key": topic_key, "why": str(exc)})


async def read_new_games(db, user_id: str, now: Optional[datetime] = None) -> Dict[str, List[Any]]:
    """(a) After new games are analysed (and the coach file rebuilt). Returns
    what it did: {"proposed", "evidence_added", "left_alone", "refused"}."""
    now = now or datetime.now(timezone.utc)
    log: Dict[str, List[Any]] = {"proposed": [], "evidence_added": [], "left_alone": [], "refused": []}
    try:
        from services.player_coach_file import read_student

        habit = (await read_student(db, user_id) or {}).get("habit") or {}
        topic = str(habit.get("practice_key") or habit.get("kind") or "")
        from services import coaching_relationship as cr

        if not topic or not cr.valid_topic(topic):
            return log
        doc = await db[cr.COLLECTION].find_one({"user_id": user_id, "topic_key": topic},
                                               {"_id": 0, "events": 1, "objective_plan": 1})
        moments = await _habit_moments(db, user_id)
        evidence = [_move_evidence(m["game_id"], f"m{m['move_number']}") for m in moments
                    if m.get("game_id") and m.get("move_number")]
        obj = co.objective_of(doc or {})
        if obj and obj["status"] == "seen":
            log["left_alone"].append(topic)
            return log
        if obj and obj["status"] == "suspected":
            added = await co.add_evidence(db, user_id, topic, evidence)
            if added:
                log["evidence_added"].append({"topic_key": topic, "added": added})
            return log
        old = {(r.get("kind"), r.get("id")) for r in (obj or {}).get("evidence") or []}
        fresh = [r for r in evidence if (r["kind"], r["id"]) not in old]
        if obj and obj["status"] == "dropped" and not fresh:
            # Dropped on this evidence already; only new moves reopen it.
            log["left_alone"].append(topic)
            return log
        await _propose(db, user_id, topic, strand="repair", kind="does_not_notice",
                       title=co.objective_title(topic) or str(habit.get("label") or ""),
                       what_to_do=str(habit.get("rule") or ""), evidence=fresh or evidence, now=now, log=log)
    except Exception:                                           # noqa: BLE001
        logger.exception("new games not read into objectives for %s", user_id)
    return log


async def _habit_moments(db, user_id: str) -> List[Dict[str, Any]]:
    """The habit's moments with their game and move (the stored coach file;
    student_read keeps only one example)."""
    from services.player_coach_file import COLLECTION

    doc = await db[COLLECTION].find_one({"user_id": user_id}, {"_id": 0, "habit.moments": 1})
    return [m for m in (((doc or {}).get("habit") or {}).get("moments") or []) if isinstance(m, Mapping)]


async def read_explanation(db, user_id: str, topic_key: Optional[str], game_id: Any, ply: Any, *,
                           answer: Optional[str] = None, said: Optional[str] = None,
                           now: Optional[datetime] = None,
                           classify: Optional[Callable[[str], Awaitable[Optional[str]]]] = None
                           ) -> Dict[str, Any]:
    """(b) His explanation of one move. `topic_key`: the topic the move is
    talked about under; `answer`: the talk's answer code; `said`: his own
    words. `classify`: how words a code cannot settle are read (the model by
    default; None in a test means code only)."""
    now = now or datetime.now(timezone.utc)
    out: Dict[str, Any] = {"code": None, "kind_changed": [], "evidence_added": [], "proposed": [],
                           "refused": []}
    try:
        code = explanation_code(answer, said)
        if code is None and str(said or "").strip() and classify is not None:
            code = await classify(str(said))
        out["code"] = code
        if code not in EXPLAIN_CODES:
            return out
        move = _move_evidence(game_id, ply)
        docs = await _objective_docs(db, user_id)
        about = [d for d in docs if d.get("topic_key") == topic_key
                 or any((r.get("id") == move["id"]) for r in (d.get("objective_plan") or {}).get("evidence") or [])]
        for d in about:
            obj = co.objective_of(d)
            if not obj or obj["status"] == "dropped":
                continue
            key = obj["topic_key"]
            if code == "clock" and obj.get("kind") in _NOT_THESE_AFTER_CLOCK:
                if await co.change_kind(db, user_id, key, "does_not_apply", surface="explanation", now=now):
                    out["kind_changed"].append({"topic_key": key, "from": obj.get("kind"), "to": "does_not_apply"})
            if obj["status"] == "suspected" and await co.add_evidence(db, user_id, key, [move]):
                out["evidence_added"].append(key)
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
