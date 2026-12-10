"""How the coach follows what one student is learning.

What this answers
-----------------
Progress ("Your Chess Journey") has to say, for the thing the student is
working on: why I picked it, what you have looked at, what you have worked
out, what you have done with my help, what you have done on your own, what
turns up in your own games, what is left, and what I want to do next. It also
has to say the same for the objectives we have already been through, because
the coach revisits, rests and changes them -- `missed_tactic` was this
student's objective from 17 October, was set aside on 31 October, and came
back on 1 December (`user_active_focus`, read 2026-12-10).

One function, `development_for`, which `routes/player.py` calls through
`progress_student`. No new store, no new objective system: every number below
comes from a record some other part of the product already writes.

Two rules the brief states and this module enforces in code
-----------------------------------------------------------
**Four kinds of evidence, none standing for another.** Understanding, practice
with help, practice alone and what happens in a real game are different
things. The old page said "Only the last one counts as getting better", which
is wrong in both directions: finishing a lesson is not mastery, and a student
who has understood something has not learnt nothing. So each kind is reported
separately, with its own state, and nothing is rolled up into a single score.

**Activity is not an outcome.** Opening a lesson is `explored`, never
`understood`. `plan_activity` rows are written when a task is OPENED
(`daily_plan.tick`: "done by opening"), so they can only ever prove that the
student looked. Where a store says outright that it cannot tell, we say so:
every one of this student's `puzzle_attempts` carries
`measurement.assistance == "not_measured"`, so a correct answer there is not
reported as done on his own unless `puzzle_reveals` shows nothing was showing.

What is deliberately NOT here
-----------------------------
* `focus_outcome_shadow` holds a daily verdict per objective. On three
  consecutive days for this student it read improved (-60.3%), improved
  (-32.8%), then regressed (+31.0%) on 11, 13 and 20 games. It is a shadow
  store and it flaps, so it never reaches a student. The verdict stays with
  `progress_student.change_section`, which knows what it has the games to
  call, and is passed in as `change`.
* `watch_sessions`: all 173 documents in production, every user, are
  `status: "ready"` -- prepared, never played through. Watch therefore has no
  outcome to contribute and is reported as waiting, not as a count.
* `concept_observations` names skills (`opening_center`, `coached_development`)
  that share no identifier with the lessons a student completes
  (`geometry_knight_shared_square`, `mate_kq_vs_k`). Joining them would need a
  mapping nobody has written, so no lesson-to-game claim is made from it.
"""
from __future__ import annotations

import asyncio
import hashlib
import logging
from datetime import datetime, timezone
from typing import Any, Awaitable, Dict, List, Mapping, Optional, Sequence, Tuple

logger = logging.getLogger(__name__)

SCHEMA_VERSION = "journey_development.v1"

# How many objectives the student sees at once: the current one and up to three
# we have been through. More than that reads as a filing cabinet.
OBJECTIVES_SHOWN = 4
TIMELINE_SHOWN = 20

# A focus document is a coaching decision only if its status is one of these.
# The rest are pipeline churn: this student has five `superseded_v6/v7/v8`
# documents for `piece_safety` written within 50 minutes of each other on
# 2 July 2026, which would read as "you worked on piece safety five times that
# afternoon". Dropping them is the difference between a history and a log.
DECIDED = ("active", "escalated", "completed",
           "closed_unresolvable_metric", "closed_detector_not_plannable")

# `tactic:*` practice is "something you could have won", which is the
# `missed_tactic` objective in its own words. The `gap:<topic>:<detector>`
# family already carries its topic.
TACTIC_OBJECTIVE = "missed_tactic"

KIND_TITLES = {
    "explored": "What you have looked at",
    "understood": "What you have worked out",
    "with_help": "What you have done with my help",
    "alone": "What you have done on your own",
    "in_games": "What shows up in your own games",
}
KIND_ORDER = ("explored", "understood", "with_help", "alone", "in_games")

SURFACE_TITLES = {
    "review": "Going through your games",
    "play": "Playing with me",
    "watch": "Watching a game together",
    "learn": "Lessons",
    "openings": "Your openings",
    "chat": "Talking it over",
    "practice": "Practice positions",
}
SURFACE_ORDER = ("review", "play", "practice", "learn", "chat", "openings", "watch")


# --------------------------------------------------------------------------
# helpers shared with the v1 page, so two surfaces cannot word a date or a
# count two different ways
# --------------------------------------------------------------------------
def _h():
    from services.progress_student import _day, _game_link, _n, _when
    return _when, _day, _n, _game_link


async def _safe(name: str, read: Awaitable[Any], fallback: Any) -> Any:
    """One source, on its own. A store that is down costs its own rows only."""
    try:
        return await read
    except Exception as exc:                                       # noqa: BLE001
        logger.warning("journey_development: %s unavailable (%s)", name, str(exc)[:160])
        return fallback


def _practice_keys(topic: str) -> Tuple[str, ...]:
    """Every identifier under which this objective's practice is filed."""
    keys = {topic}
    try:
        from services.objective_practice import OBJECTIVE_ALIASES
        keys.add(OBJECTIVE_ALIASES.get(topic, topic))
    except Exception:                                              # noqa: BLE001
        pass
    return tuple(k for k in keys if k)


def _lesson_skills(topic: str) -> Tuple[str, ...]:
    from services.progress_student import _LESSON_SKILLS

    return tuple(_LESSON_SKILLS.get(topic, (topic,)))


def _belongs(quality_id: Any, topic: str) -> bool:
    """Is this piece of practice about this objective?

    `gap:piece_safety:destination_safety_exact` carries its topic in the
    middle. `tactic:fork_with_stored_payoff` has no topic and belongs to
    "spotting what you can win".
    """
    q = str(quality_id or "")
    if not q or not topic:
        return False
    if q.startswith(f"gap:{topic}:"):
        return True
    return q.startswith("tactic:") and topic == TACTIC_OBJECTIVE


def _step(text: str, when: Optional[datetime], href: Optional[str], came_from: str) -> Dict[str, Any]:
    _, day, _n, _gl = _h()
    return {"text": text, "when": day(when), "href": href, "from": came_from}


def _kind(key: str, state: str, text: str,
          steps: Optional[Sequence[Mapping[str, Any]]] = None,
          how_known: Optional[str] = None) -> Dict[str, Any]:
    """One kind of evidence. `how_known` sits behind a tap, never in the line.

    Every claim that rests on an inference carries one, so a student (or
    Mohit) can see what it was read off.
    """
    return {"key": key, "title": KIND_TITLES[key], "state": state,
            "text": text, "steps": list(steps or [])[:3], "how_known": how_known}


# --------------------------------------------------------------------------
# the reads: all small, all keyed by the student, none of them game_analyses
# --------------------------------------------------------------------------
_FOCUS_FIELDS = {"_id": 0, "topic_key": 1, "status": 1, "started_at": 1,
                 "locked_until": 1, "picker_evidence_count": 1, "picker_score": 1,
                 "not_plannable": 1, "instruction_text": 1}


async def _focus_rows(db, user_id: str) -> List[Dict[str, Any]]:
    return await db.user_active_focus.find(
        {"user_id": user_id, "topic_key": {"$ne": None}},
        _FOCUS_FIELDS).sort("started_at", -1).to_list(60)


async def _lessons(db, user_id: str) -> List[Dict[str, Any]]:
    """Lessons the student actually sat in front of.

    `rollout_mode: "shadow"` sessions are written by the review adapter from a
    game observation (`origin: "external_game_observation"`): the student never
    saw them. Eight of this student's 27 are shadow, and counting them would
    tell him he had opened a lesson he has never opened.
    """
    return await db.learning_sessions.find(
        {"user_id": user_id, "rollout_mode": {"$ne": "shadow"},
         "status": {"$ne": "shadow"}},
        {"_id": 0, "skill_id": 1, "content_id": 1, "lesson_type": 1, "status": 1,
         "title": 1, "descriptor.title": 1, "created_at": 1, "updated_at": 1},
    ).sort("created_at", -1).to_list(60)


async def _attempts(db, user_id: str) -> List[Dict[str, Any]]:
    return await db.puzzle_attempts.find(
        {"user_id": user_id},
        {"_id": 0, "puzzle_id": 1, "correct": 1, "at": 1, "topic": 1,
         "attempt_context": 1, "admission.quality_id": 1,
         "measurement.assistance": 1, "measurement.first_answer": 1,
         "measurement.retry_index": 1, "measurement.answer_revealed_before_attempt": 1,
         "measurement.measurement_status": 1},
    ).sort("at", -1).to_list(200)


async def _reveals(db, user_id: str) -> Dict[str, datetime]:
    """When the answer was put on screen, per puzzle.

    The only record that can turn a correct answer into "on your own":
    `measurement.answer_revealed_before_attempt` is `"not_measured"` on every
    one of this student's attempts.
    """
    _when, _d, _n, _gl = _h()
    out: Dict[str, datetime] = {}
    for row in await db.puzzle_reveals.find(
            {"user_id": user_id}, {"_id": 0, "puzzle_id": 1, "created_at": 1}).to_list(300):
        at = _when(row.get("created_at"))
        pid = str(row.get("puzzle_id") or "")
        if pid and at and (pid not in out or at < out[pid]):
            out[pid] = at
    return out


async def _solves(db, user_id: str, topic: str) -> List[Dict[str, Any]]:
    return await db.training_solve_attempts.find(
        {"user_id": user_id, "pattern_type": {"$in": list(_practice_keys(topic))}},
        {"_id": 0, "solved": 1, "assistance": 1, "attempted_at": 1, "pattern_type": 1},
    ).sort("attempted_at", -1).to_list(200)


async def _plan_rows(db, user_id: str) -> List[Dict[str, Any]]:
    return await db.plan_activity.find(
        {"user_id": user_id}, {"_id": 0, "step_key": 1, "action": 1, "ref": 1, "at": 1},
    ).sort("at", -1).to_list(80)


async def _reflections(db, user_id: str) -> List[Dict[str, Any]]:
    return await db.reflection_sessions.find(
        {"user_id": user_id},
        {"_id": 0, "reflection_kind": 1, "game_id": 1, "created_at": 1,
         "coaching.about": 1, "coaching.move_number": 1},
    ).sort("created_at", -1).to_list(30)


async def _accepted(db, user_id: str) -> List[Dict[str, Any]]:
    return await db.player_accepted_causes.find(
        {"user_id": user_id},
        {"_id": 0, "game_id": 1, "created_at": 1, "answered_before_reveal": 1,
         "selected_option_id": 1, "fundamental": 1, "event_id": 1},
    ).sort("created_at", -1).to_list(30)


async def _replies(db, user_id: str) -> List[Dict[str, Any]]:
    return await db.reply_check_responses.find(
        {"user_id": user_id},
        {"_id": 0, "game_id": 1, "move_number": 1, "kind": 1, "recorded_at": 1,
         "derived.reply_names_the_capture": 1, "derived.move_holds": 1,
         "answers.recognised": 1},
    ).sort("recorded_at", -1).to_list(30)


async def _board_lines(db, user_id: str) -> List[Dict[str, Any]]:
    return await db.line_board_events.find(
        {"user_id": user_id}, {"_id": 0, "game_id": 1, "kind": 1, "class": 1,
                               "found": 1, "move": 1, "at": 1},
    ).sort("at", -1).to_list(40)


async def _coach_games(db, user_id: str) -> List[Dict[str, Any]]:
    return await db.coach_sessions.find(
        {"user_id": user_id, "game_mode": {"$in": ["coach", "play"]}},
        {"_id": 0, "session_id": 1, "game_mode": 1, "evidence_mode": 1,
         "status": 1, "result": 1, "created_at": 1},
    ).sort("created_at", -1).to_list(20)


async def _watch(db, user_id: str) -> List[Dict[str, Any]]:
    """The games prepared for him, with what he did at their stops.

    The stop count comes from the session document; what he did comes from
    `watch_answers`, which is deliberately not in that document because the
    worker rewrites the whole thing (`scripts/watch_session_worker.py:193`).
    """
    from services import watch_answers

    sessions, answers = await asyncio.gather(
        db.watch_sessions.find(
            {"user_id": user_id},
            {"_id": 0, "game_id": 1, "status": 1, "created_at": 1, "stops.ply": 1},
        ).sort("created_at", -1).to_list(10),
        watch_answers.answers_for(db, user_id, limit=200),
    )
    done = watch_answers.by_game(answers)
    for row in sessions:
        mine = done.get(str(row.get("game_id") or "")) or []
        stops = list(row.get("stops") or [])
        row["went_through"] = watch_answers.went_through(stops, mine)
        row["stops"] = len(stops)
        row["answered"] = len(mine)
        row["found"] = watch_answers.found_count(mine)
        row["last_try"] = max((a.get("at") for a in mine if a.get("at")), default=None)
    return sessions


async def _openings(db, user_id: str) -> List[Dict[str, Any]]:
    return await db.user_opening_progress.find(
        {"user_id": user_id},
        {"_id": 0, "opening_name": 1, "times_applied_in_games": 1, "quiz_scores": 1,
         "correct_applications": 1, "mastery_level": 1, "last_practiced_at": 1},
    ).sort("last_practiced_at", -1).to_list(40)


# --------------------------------------------------------------------------
# the objective's own history
# --------------------------------------------------------------------------
def _runs(rows: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """The coaching decisions, newest first, one per objective.

    Same topic twice is the coach coming back to it, which is worth saying
    once; the same topic five times in an hour is the picker being rerun,
    which is worth saying never.
    """
    _when, _d, _n, _gl = _h()
    kept: Dict[str, Dict[str, Any]] = {}
    for row in rows:
        if str(row.get("status") or "") not in DECIDED:
            continue
        topic = str(row.get("topic_key") or "")
        started = _when(row.get("started_at"))
        if not topic or not started:
            continue
        seen = kept.get(topic)
        if seen is None:
            kept[topic] = {"topic": topic, "status": str(row.get("status")),
                           "started": started, "until": _when(row.get("locked_until")),
                           "earliest": started, "times": 1,
                           "evidence": row.get("picker_evidence_count"),
                           "score": row.get("picker_score"),
                           "beaten_by": [str(n.get("topic") or "") for n in
                                         (row.get("not_plannable") or [])
                                         if isinstance(n, Mapping)]}
        else:
            seen["times"] += 1
            if started < seen["earliest"]:
                seen["earliest"] = started
    return sorted(kept.values(), key=lambda r: r["started"], reverse=True)


def _state_of(run: Mapping[str, Any], current_topic: str) -> Tuple[str, str, str]:
    """(state, what the state is called, how the coach says it)."""
    _when, day, _n, _gl = _h()
    since, until = day(run["started"]), day(run.get("until"))
    if run["topic"] == current_topic:
        return "current", "What we are on now", f"We started on this on {since}."
    if run["status"] == "escalated":
        ended = f" until {until}" if until else ""
        return ("resting", "Set aside for now",
                f"We worked on this from {since}{ended} and then moved on to "
                "something else. It was not finished.")
    if run["status"] == "completed":
        return "earlier", "Done with for now", f"You came through this one; we started it on {since}."
    return ("earlier", "Stopped",
            f"We started this on {since} and stopped: I could not see it clearly "
            "enough in your own games to keep teaching it.")


def _why_chosen(run: Mapping[str, Any], why: Optional[str]) -> Optional[str]:
    """Why this objective and not another one.

    `why`, when the caller has it, is built from the student's own games
    (`progress_student.working_on_section`) and beats anything here. The
    fallback is a fact about the choice, not the instruction that follows from
    it: the picker ranks what it can both teach and set practice on, and this
    student's top-scoring topic (`threat_awareness`, score 33.9 on
    2026-12-01) sat in `not_plannable` while `missed_tactic` was assigned. So
    "the worst thing in your games" would be false, and "the worst thing I can
    teach you and give you practice on" is exactly true.
    """
    text = (why or "").strip()
    if text:
        return text
    if run.get("score") is None and not run.get("evidence"):
        return None
    if run.get("beaten_by"):
        return ("I picked this because, of everything I can both teach you and set "
                "you practice on, it was costing you the most.")
    return "I picked this because it was costing you more than anything else in your games."


def _revisited(run: Mapping[str, Any]) -> Optional[str]:
    _when, day, _n, _gl = _h()
    if run.get("times", 1) < 2 or not run.get("earliest"):
        return None
    return (f"This is not the first time: we first worked on it on "
            f"{day(run['earliest'])} and came back to it on {day(run['started'])}.")


# --------------------------------------------------------------------------
# the five kinds, for one objective
# --------------------------------------------------------------------------
def _opening_name(row: Mapping[str, Any]) -> str:
    """`user_opening_progress.opening_name` holds both "Queen's Gambit" and
    `philidor_defense` (both read in production), and a student must never see
    the second one as written."""
    name = str(row.get("opening_name") or "").strip()
    if name and name == name.lower() and ("_" in name or " " not in name):
        return name.replace("_", " ").title()
    return name or "that opening"


def _lesson_title(row: Mapping[str, Any]) -> str:
    return (str(row.get("title") or "").strip()
            or str(((row.get("descriptor") or {}) if isinstance(row.get("descriptor"), Mapping)
                    else {}).get("title") or "").strip()
            or "a lesson on this")


def _explored(topic: str, lessons: Sequence[Mapping[str, Any]],
              plan: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    _when, day, _n, _gl = _h()
    skills = _lesson_skills(topic)
    steps: List[Dict[str, Any]] = []
    for row in lessons:
        if str(row.get("skill_id") or "") in skills or str(row.get("content_id") or "") in skills:
            steps.append(_step(f"You opened {_lesson_title(row)}.",
                               _when(row.get("created_at")), "/learn", "learn"))
    for row in plan:
        key = str(row.get("step_key") or "")
        if f":{topic}:" in key and str(row.get("action")) in ("learn", "find"):
            learning = row.get("action") == "learn"
            text = ("You opened the lesson on this." if learning
                    else "You opened one of your own moments on this.")
            ref = str(row.get("ref") or "")
            href = "/learn" if learning else None
            if not learning and ":" in ref:
                gid, _, mv = ref.partition(":")
                href = _gl(gid, mv)
            steps.append(_step(text, _when(row.get("at")), href, "learn" if learning else "review"))
    if not steps:
        return _kind("explored", "nothing_yet",
                     "We have not opened anything together on this one yet.")
    return _kind("explored", "shown",
                 f"You have come to this {_n(len(steps), 'time')} to look at it.", steps,
                 "This is what you have opened and looked at. It says nothing yet "
                 "about what stuck.")


def _understood(topic: str, lessons: Sequence[Mapping[str, Any]],
                accepted: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    """Working something out, as opposed to having it explained.

    Everything in here is the student saying the thing himself: a cause he
    named before the answer was shown, or a lesson he finished.

    Only evidence that carries THIS objective's own identifier gets in. The
    reply checks, the lines he played out in review and the causes he accepted
    are real work, but they are filed under their own vocabulary
    (`fundamental: "threat_awareness"`, `quality_id:
    "review:verified_single_game_cause"`) with no published mapping onto a
    focus topic. Inventing one would put another objective's evidence under
    this heading, so that work is reported under `surfaces` instead, where it
    claims nothing about which objective it served.
    """
    _when, day, _n, _gl = _h()
    skills = _lesson_skills(topic)
    steps: List[Dict[str, Any]] = []
    for row in lessons:
        if row.get("status") == "completed" and (
                str(row.get("skill_id") or "") in skills
                or str(row.get("content_id") or "") in skills):
            steps.append(_step(f"You went all the way through {_lesson_title(row)}.",
                               _when(row.get("updated_at") or row.get("created_at")),
                               "/learn", "learn"))
    for row in accepted:
        if row.get("answered_before_reveal") and str(row.get("fundamental") or "") == topic:
            steps.append(_step("You said what had gone wrong before I showed you.",
                               _when(row.get("created_at")),
                               _gl(row.get("game_id"), None), "review"))
    steps.sort(key=lambda s: s["when"] or "", reverse=True)
    if not steps:
        return _kind("understood", "nothing_yet",
                     "I have explained this one, but I have not yet heard it back "
                     "from you in your own words.")
    return _kind("understood", "shown",
                 f"You have worked this one through {_n(len(steps), 'time')}.",
                 steps,
                 "A lesson you finished, or a cause you named before I showed you "
                 "the answer.")


HELP_NONE, HELP_GIVEN, HELP_UNKNOWN = "none", "helped", "unknown"


def _help_read(attempts: Sequence[Mapping[str, Any]],
               reveals: Mapping[str, datetime]) -> List[Tuple[Mapping[str, Any], str]]:
    """What was on screen for each attempt: none, help, or not knowable.

    An attempt written since `services/practice_assistance.py` carries the
    answer, measured on the server. An older one says `"not_measured"` and
    means it, so two things are still readable about it: whether the answer
    had been revealed for that position, and whether the student had already
    answered that same position before (`first_answer` was hard-coded `True`
    on every old row, so it proves nothing and is not used). The second
    matters because the motif and theme drills hand the answer back with every
    try, which makes a later try at the same position a try after seeing it.
    """
    from services import practice_assistance as pa

    _when, _d, _n, _gl = _h()
    ordered = sorted(attempts, key=lambda r: _when(r.get("at")) or datetime.min.replace(
        tzinfo=timezone.utc))
    answered: set = set()
    read: List[Tuple[Mapping[str, Any], str]] = []
    for row in ordered:
        pid = str(row.get("puzzle_id") or "")
        measure = row.get("measurement") or {}
        assistance = str(measure.get("assistance") or "")
        retried = bool(measure.get("retry_index")) or measure.get("first_answer") is False
        if assistance in pa.HELPED:
            state = HELP_GIVEN
        elif assistance == pa.NONE:
            # Nothing was on screen. A later guess at the same position is
            # still unaided, but it is not "found it first time", so it is
            # not put in either column.
            state = HELP_UNKNOWN if retried else HELP_NONE
        else:
            at = _when(row.get("at"))
            shown = reveals.get(pid)
            if shown and at and shown <= at:
                state = HELP_GIVEN
            elif retried or pid in answered:
                state = HELP_UNKNOWN
            else:
                state = HELP_NONE
        answered.add(pid)
        read.append((row, state))
    read.reverse()
    return read


def _assisted(topic: str, attempts: Sequence[Tuple[Mapping[str, Any], str]],
              solves: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    """Got there, with something helping: a hint, or the answer shown once.

    Only this objective's own practice counts here. A Play-with-Coach game is
    assisted practice too (`evidence_mode: "practice_assisted"`), but nothing
    in that record says which objective the game exercised, so it is reported
    under `surfaces` and not folded in as proof on this objective.
    """
    _when, day, _n, _gl = _h()
    steps: List[Dict[str, Any]] = []
    for row, help_state in attempts:
        if not row.get("correct") or help_state != HELP_GIVEN or not _belongs(
                ((row.get("admission") or {}) or {}).get("quality_id"), topic):
            continue
        steps.append(_step("You found it, with the answer or a hint already in front "
                           "of you.", _when(row.get("at")), None, "practice"))
    for row in solves:
        if row.get("solved") and row.get("assistance") not in (None, "none"):
            steps.append(_step("You found it in practice, with a hint.",
                               _when(row.get("attempted_at")), None, "practice"))
    steps.sort(key=lambda s: s["when"] or "", reverse=True)
    if not steps:
        return _kind("with_help", "nothing_yet",
                     "We have not worked through one of these side by side yet.")
    return _kind("with_help", "shown",
                 f"With a hand from me, you got there {_n(len(steps), 'time')}.", steps,
                 "Positions where a hint was given, or where the answer had been "
                 "put on screen for that position before.")


def _alone(topic: str, attempts: Sequence[Tuple[Mapping[str, Any], str]],
           solves: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    """On your own -- and only where the records can show nothing was showing.

    Every attempt written before 10 December 2026 carries
    `measurement.assistance: "not_measured"` and says so in its own
    `evidence_limitations`, so for those this rests on what is still readable
    (see `_help_read`). Attempts written since carry the server's own answer.
    """
    _when, day, _n, _gl = _h()
    steps: List[Dict[str, Any]] = []
    tried = unprovable = 0
    for row, help_state in attempts:
        if not _belongs(((row.get("admission") or {}) or {}).get("quality_id"), topic):
            continue
        tried += 1
        if not row.get("correct") or help_state == HELP_GIVEN:
            continue
        if help_state == HELP_NONE:
            steps.append(_step("You found it first time, with nothing showing.",
                               _when(row.get("at")), None, "practice"))
        else:
            unprovable += 1
    for row in solves:
        tried += 1
        if row.get("solved") and row.get("assistance") == "none":
            steps.append(_step("You solved it in practice with no hint.",
                               _when(row.get("attempted_at")), None, "practice"))
        elif row.get("solved"):
            unprovable += 1
    if steps:
        return _kind("alone", "shown",
                     f"You got there first time, with nothing showing, "
                     f"{_n(len(steps), 'time')}.", steps[:3],
                     "Your first answer to a position whose answer had never been "
                     "put on screen for you. Where I cannot see that either way, I "
                     "leave it out of this.")
    if unprovable:
        return _kind("alone", "unknown",
                     "You have got some of these right. I could not see whether the "
                     "answer was on screen at the time, so I would rather we do a few "
                     "more before I put them here.")
    if tried:
        return _kind("alone", "nothing_yet",
                     f"You have had a go at {_n(tried, 'position')} on this. Doing one "
                     "with nothing showing is the part still ahead of us.")
    return _kind("alone", "nothing_yet", "We have not set you one of these on your own yet.")


# How the games read, in the coach's own voice. `change_section` decides what
# it has the games to call; this only says it as a person would. The old
# wording ("I can count it, but not call it yet.") is the measurement-report
# voice the brief removes.
_GAMES_SAID = {
    "steadier": ("shown", "It has been going wrong less often in your own games, "
                          "with nobody helping you."),
    "slipping": ("watch", "It has been happening more often lately, not less."),
    "no_clear_change": ("watch", "It is still happening about as often as it was."),
    "counted": ("watching", "I can see it happening in your games. I am watching "
                            "whether it slows down, and I will tell you when I am sure."),
    "not_enough": ("watching", "You have not played enough since we started for me "
                               "to tell you either way yet."),
    "too_close": ("watching", "Too soon for me to tell you how this one is going."),
    "no_games_since": ("watching", "No new games of yours to look at since we started this."),
    "not_measured": ("unknown", "This is one I cannot follow move by move in your games, "
                                "so I go by what we see together."),
    "unavailable": ("unknown", "I could not look at your games just now."),
}


def _in_games(change: Optional[Mapping[str, Any]], *, next_idea: bool = False) -> Dict[str, Any]:
    if next_idea:
        return _kind("in_games", "unknown", "This idea is new, so there is nothing to look for in your games yet.")
    if not change:
        return _kind("in_games", "unknown", _GAMES_SAID["unavailable"][1])
    state, text = _GAMES_SAID.get(str(change.get("status")), _GAMES_SAID["unavailable"])
    fact = str(change.get("fact") or "").strip()
    steps = []
    if fact:
        steps.append(_step(fact, None, (change.get("game") or {}).get("href"), "games"))
    return _kind("in_games", state, text, steps)


# --------------------------------------------------------------------------
# section 11: what each coaching experience has actually produced
# --------------------------------------------------------------------------
def _surfaces(reflections: Sequence[Mapping[str, Any]],
              accepted: Sequence[Mapping[str, Any]],
              replies: Sequence[Mapping[str, Any]],
              lines: Sequence[Mapping[str, Any]],
              coach_games: Sequence[Mapping[str, Any]],
              watch: Sequence[Mapping[str, Any]],
              lessons: Sequence[Mapping[str, Any]],
              openings: Sequence[Mapping[str, Any]],
              attempts: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """One row per place we work together, saying what came of it.

    Never a count of visits. A surface with nothing to show says what is
    waiting there instead, which is true and is also the honest answer when a
    surface records no outcome at all -- Watch has recorded none, ever.
    """
    _when, day, _n, _gl = _h()
    reviews = [r for r in reflections if r.get("reflection_kind") == "game_review_event"]
    chats = [r for r in reflections if r.get("reflection_kind") == "coaching_conversation"]
    named = [r for r in accepted if r.get("answered_before_reveal")]
    held = [r for r in replies if (r.get("derived") or {}).get("reply_names_the_capture")]
    played_lines = [r for r in lines if r.get("kind") == "move"]
    good_lines = [r for r in played_lines if r.get("class") == "good"]
    done_lessons = [r for r in lessons if r.get("status") == "completed"]
    open_lessons = [r for r in lessons if r.get("status") != "completed"]
    applied = [o for o in openings if (o.get("times_applied_in_games") or 0) > 0]
    right = [a for a in attempts if a.get("correct")]

    def row(key: str, state: str, text: str, when: Optional[datetime],
            href: Optional[str]) -> Dict[str, Any]:
        return {"key": key, "title": SURFACE_TITLES[key], "state": state,
                "text": text, "last": day(when), "href": href}

    out: List[Dict[str, Any]] = []

    if named or held or reviews:
        when = _when((reviews or named or held)[0].get("created_at")
                     or (held[0].get("recorded_at") if held else None))
        bits = []
        if named:
            bits.append(f"you named what went wrong before I showed you {_n(len(named), 'time')}")
        if held:
            bits.append(f"you named their answer back {_n(len(held), 'time')}")
        text = ("We have gone through your games together, and "
                + ", and ".join(bits) + "." if bits else
                "We have gone through your games together, though you have not "
                "yet told me what you saw in one.")
        out.append(row("review", "used", text, when, _gl((reviews or [{}])[0].get("game_id"), None)))
    else:
        out.append(row("review", "nothing_yet",
                       "Your games are read and waiting for us to go through one together.",
                       None, "/lab"))

    if coach_games:
        latest = coach_games[0]
        assisted = [g for g in coach_games if g.get("evidence_mode") == "practice_assisted"]
        text = ("You have played with me alongside you, so what you did there is "
                "practice with help, not yet proof on your own."
                if assisted else
                "You have played games against me. I watch those the same way I "
                "watch your own games.")
        out.append(row("play", "used", text, _when(latest.get("created_at")), "/play-with-coach"))
    else:
        out.append(row("play", "nothing_yet",
                       "We have not played a game together yet.", None, "/play-with-coach"))

    if right:
        out.append(row("practice", "used",
                       f"In practice you have found the right move {_n(len(right), 'time')}. "
                       "For some of those I could not see whether the answer was on "
                       "screen, so I keep them apart from what you did with nothing showing.",
                       _when(right[0].get("at")), "/training"))
    elif attempts:
        out.append(row("practice", "nothing_yet",
                       "You have had a go at some practice positions. None has come "
                       "out right yet, which usually means I set them too hard.",
                       _when(attempts[0].get("at")), "/training"))
    else:
        out.append(row("practice", "nothing_yet",
                       "There is practice waiting that comes from your own games.",
                       None, "/training"))

    if done_lessons:
        out.append(row("learn", "used",
                       f"You have been through {_n(len(done_lessons), 'lesson')} end to end.",
                       _when(done_lessons[0].get("created_at")), "/learn"))
    elif open_lessons:
        out.append(row("learn", "nothing_yet",
                       f"You have {_n(len(open_lessons), 'lesson')} open that you have "
                       "not finished. We can pick one up where you left it.",
                       _when(open_lessons[0].get("created_at")), "/learn"))
    else:
        out.append(row("learn", "nothing_yet", "No lesson opened yet.", None, "/learn"))

    if chats:
        out.append(row("chat", "used",
                       "We have talked a move through in your own words.",
                       _when(chats[0].get("created_at")),
                       _gl(chats[0].get("game_id"), (chats[0].get("coaching") or {}).get("move_number"))))
    else:
        # Free chat in Play with Coach answers in the moment and keeps nothing
        # (`services/coach_chat.py` writes to no store), so the only talking
        # that can reach this story is the conversation in game review.
        out.append(row("chat", "nothing_yet",
                       "We have not talked a position through together yet.", None, "/lab"))

    if applied:
        # `times_applied_in_games` is incremented in `routes/coach_play.py`
        # when a move inside a game AGAINST THE COACH matches the opening's
        # main line, and only for an opening he was taught first. So it is
        # "with me", never "in a real game", and the "after we went through
        # it" half is warranted by the `times_practiced > 0` guard there.
        out.append(row("openings", "used",
                       f"You played the book moves of the {_opening_name(applied[0])} in "
                       "a game with me, after we had been through it together.",
                       _when(applied[0].get("last_practiced_at")
                             or applied[0].get("introduced_at")), "/openings"))
    elif openings:
        out.append(row("openings", "nothing_yet",
                       f"You have looked at {_n(len(openings), 'opening')}. I have not "
                       "yet seen one of them turn up in a game of yours.",
                       _when(openings[0].get("last_practiced_at")
                             or openings[0].get("introduced_at")), "/openings"))

    tried_at = [w for w in watch if w.get("answered")]
    if tried_at:
        # Having a go at a stop is practice at a position I chose, so this
        # says what he did and stops short of calling it learnt.
        answered = sum(w["answered"] for w in tried_at)
        found = sum(w["found"] for w in tried_at)
        through = [w for w in tried_at if w.get("went_through")]
        text = (f"We have watched together, and you had a go yourself at "
                f"{_n(answered, 'moment')}" + (f", finding the move {_n(found, 'time')}."
                                               if found else "."))
        if through:
            text += f" You went through {_n(len(through), 'game')} to the end with me."
        out.append(row("watch", "used", text,
                       _when(tried_at[0].get("last_try") or tried_at[0].get("created_at")),
                       "/watch"))
    elif watch:
        out.append(row("watch", "nothing_yet",
                       "Your games are prepared for us to watch together. We have "
                       "not sat through one yet.", _when(watch[0].get("created_at")),
                       "/watch"))

    order = {k: i for i, k in enumerate(SURFACE_ORDER)}
    return sorted(out, key=lambda r: order.get(r["key"], 99))


# --------------------------------------------------------------------------
# the timeline: one story, every surface in it
# --------------------------------------------------------------------------
def _timeline(runs: Sequence[Mapping[str, Any]], lessons: Sequence[Mapping[str, Any]],
              reflections: Sequence[Mapping[str, Any]], accepted: Sequence[Mapping[str, Any]],
              replies: Sequence[Mapping[str, Any]], lines: Sequence[Mapping[str, Any]],
              coach_games: Sequence[Mapping[str, Any]], attempts: Sequence[Mapping[str, Any]],
              watch: Sequence[Mapping[str, Any]], titles: Mapping[str, str]) -> List[Dict[str, Any]]:
    _when, day, _n, _gl = _h()
    rows: List[Tuple[datetime, Dict[str, Any]]] = []

    def add(when: Optional[datetime], kind: str, text: str, href: Optional[str] = None) -> None:
        if when:
            rows.append((when, {"when": day(when), "kind": kind, "text": text, "href": href}))

    for run in runs:
        add(run["started"], "objective",
            f"We started on {titles.get(run['topic'], run['topic'])}.", "/progress")
    for row in lessons[:6]:
        done = row.get("status") == "completed"
        add(_when(row.get("created_at")), "lesson",
            ("You finished " if done else "You opened ") + _lesson_title(row) + ".", "/learn")
    for row in reflections[:6]:
        kind = "chat" if row.get("reflection_kind") == "coaching_conversation" else "review"
        text = ("We talked a move through together." if kind == "chat"
                else "You went through one of your games with me.")
        add(_when(row.get("created_at")), kind, text, _gl(row.get("game_id"), None))
    for row in accepted[:4]:
        if row.get("answered_before_reveal"):
            add(_when(row.get("created_at")), "review",
                "You said what had gone wrong before I showed you.",
                _gl(row.get("game_id"), None))
    for row in replies[:4]:
        if (row.get("derived") or {}).get("reply_names_the_capture"):
            add(_when(row.get("recorded_at")), "review", "You named their answer back.",
                _gl(row.get("game_id"), row.get("move_number")))
    for row in lines[:4]:
        if row.get("kind") == "move" and row.get("class") == "good":
            add(_when(row.get("at")), "review",
                "You played the line out yourself and it held up.",
                _gl(row.get("game_id"), None))
    for row in coach_games[:3]:
        add(_when(row.get("created_at")), "play", "You played a game with me.", "/play-with-coach")
    for row in [w for w in watch if w.get("answered")][:3]:
        add(_when(row.get("last_try")), "watch",
            ("You watched a game through with me and had a go at its moments."
             if row.get("went_through")
             else "We watched a game together and you had a go at its moments."),
            "/watch")
    for row in [a for a in attempts if a.get("correct")][:4]:
        add(_when(row.get("at")), "practice", "You found the right move in practice.", "/training")

    rows.sort(key=lambda r: r[0], reverse=True)
    # Two sessions on one opening on one day are one thing that happened.
    out: List[Dict[str, Any]] = []
    seen = set()
    for _at, entry in rows:
        mark = (entry["kind"], entry["text"], entry["when"])
        if mark in seen:
            continue
        seen.add(mark)
        out.append(entry)
        if len(out) >= TIMELINE_SHOWN:
            break
    return out


# --------------------------------------------------------------------------
# what changes the note
# --------------------------------------------------------------------------
def _evidence_key(parts: Sequence[Any]) -> str:
    raw = "|".join("" if p is None else str(p) for p in parts)
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]      # noqa: S324


def _latest(rows: Sequence[Mapping[str, Any]], *fields: str) -> Optional[str]:
    _when, _d, _n, _gl = _h()
    best = None
    for row in rows:
        for field in fields:
            at = _when(row.get(field))
            if at and (best is None or at > best):
                best = at
    return best.isoformat() if best else None


# --------------------------------------------------------------------------
# the one entry point
# --------------------------------------------------------------------------
async def development_for(db, user_id: str, objective: Optional[Mapping[str, Any]] = None,
                          *, change: Optional[Mapping[str, Any]] = None,
                          why: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """The development part of `GET /api/progress/student`.

    `objective` is `services.coaching_objective.active_objective`'s answer, so
    Home and Progress name the same objective (one store, one function --
    `focus_bridge.get_active_focus_bundle`). `change` is
    `progress_student.change_section`'s verdict, passed in rather than
    recomputed: it is the only thing allowed to say whether the games have got
    better, and it already costs one aggregation. `why` is the sentence
    `working_on_section` builds from the student's own counts.

    Returns None when there is nothing at all to show, so the page can leave
    the section out instead of drawing an empty card.
    """
    topic = str((objective or {}).get("topic_key") or "")
    (focus_rows, lessons, attempts, reveals, solves, plan, reflections,
     accepted, replies, lines, coach_games, watch, openings) = await asyncio.gather(
        _safe("focus history", _focus_rows(db, user_id), []),
        _safe("lessons", _lessons(db, user_id), []),
        _safe("practice attempts", _attempts(db, user_id), []),
        _safe("reveals", _reveals(db, user_id), {}),
        _safe("solves", _solves(db, user_id, topic) if topic else _nothing(), []),
        _safe("plan work", _plan_rows(db, user_id), []),
        _safe("reflections", _reflections(db, user_id), []),
        _safe("accepted causes", _accepted(db, user_id), []),
        _safe("reply checks", _replies(db, user_id), []),
        _safe("board lines", _board_lines(db, user_id), []),
        _safe("coach games", _coach_games(db, user_id), []),
        _safe("watch", _watch(db, user_id), []),
        _safe("openings", _openings(db, user_id), []),
    )

    from services.coaching_objective import objective_title
    from services.progress_student import is_next_idea

    help_read = _help_read(attempts, reveals)
    runs = _runs(focus_rows)[:OBJECTIVES_SHOWN]
    if topic and not any(r["topic"] == topic for r in runs):
        # The objective came from the coach file rather than a focus document
        # (`chosen_from: "game_read"`). It is still what we are working on.
        _when, _d, _n, _gl = _h()
        runs.insert(0, {"topic": topic, "status": "active", "times": 1,
                        "started": _when((objective or {}).get("since")) or datetime.now(timezone.utc),
                        "until": None, "earliest": None, "evidence": None})
        runs = runs[:OBJECTIVES_SHOWN]

    titles = {r["topic"]: (objective_title(r["topic"]) or r["topic"].replace("_", " "))
              for r in runs}
    if topic and (objective or {}).get("title"):
        titles[topic] = str(objective["title"])            # the name every other page uses

    objectives: List[Dict[str, Any]] = []
    for run in runs:
        state, state_text, since_text = _state_of(run, topic)
        current = state == "current"
        evidence = [
            _explored(run["topic"], lessons, plan),
            _understood(run["topic"], lessons, accepted),
            _assisted(run["topic"], help_read, solves if current else []),
            _alone(run["topic"], help_read, solves if current else []),
        ]
        if current:
            evidence.append(_in_games(change, next_idea=is_next_idea(objective)))
        else:
            # Past objectives get no verdict: `change_section` measures the
            # window since the CURRENT objective started, and reusing it for
            # another topic would be a claim about games it never looked at.
            evidence.append(_kind("in_games", "unknown",
                                  "I am not following this one in your games now that "
                                  "we are working on something else."))
        shown = [k for k in evidence if k["state"] not in ("nothing_yet",)]
        if not current and not shown:
            continue
        objectives.append({
            "key": run["topic"],
            "title": titles[run["topic"]],
            "state": state,
            "state_text": state_text,
            "since": _h()[1](run["started"]),
            "since_text": since_text,
            "revisited": _revisited(run),
            "why_chosen": _why_chosen(run, why) if current else None,
            "evidence": sorted(evidence, key=lambda k: KIND_ORDER.index(k["key"])),
            "still_to_do": _still_to_do(evidence) if current else None,
            "coach_next": _coach_next(objective, run["topic"]) if current else None,
        })

    surfaces = _surfaces(reflections, accepted, replies, lines, coach_games,
                         watch, lessons, openings, attempts)
    timeline = _timeline(runs, lessons, reflections, accepted, replies, lines,
                         coach_games, attempts, watch, titles)

    if not objectives and not timeline:
        return None

    return {
        "schema_version": SCHEMA_VERSION,
        "objectives": objectives,
        "surfaces": surfaces,
        "timeline": timeline,
        "evidence_key": _evidence_key([
            topic, len(objectives), len(timeline),
            _latest(lessons, "updated_at", "created_at"),
            _latest(attempts, "at"), _latest(solves, "attempted_at"),
            _latest(reflections, "created_at"), _latest(accepted, "created_at"),
            _latest(replies, "recorded_at"), _latest(lines, "at"),
            _latest(plan, "at"), _latest(focus_rows, "started_at"),
            (change or {}).get("status"),
        ]),
    }


async def _nothing() -> List[Dict[str, Any]]:
    return []


def _still_to_do(evidence: Sequence[Mapping[str, Any]]) -> str:
    """What is honestly left, read off the kinds -- never a ladder.

    The order of the sentences follows what is missing, not a sequence the
    student has to climb: a student who has done it in a game and never
    finished the lesson is not behind.
    """
    by_key = {k["key"]: k for k in evidence}
    missing = [k for k in ("understood", "with_help", "alone") if by_key.get(k, {}).get("state") == "nothing_yet"]
    games = by_key.get("in_games", {}).get("state")
    if games == "shown" and not missing:
        return ("Nothing is missing here. I want to see it hold up over more games "
                "before we move on.")
    if "alone" in missing or by_key.get("alone", {}).get("state") == "unknown":
        return ("What I want next is you doing this with nothing in front of you -- "
                "no hint, no answer showing.")
    if "understood" in missing:
        return "What I want next is to hear the idea back from you in your own words."
    if games in ("watch", "watching"):
        return "What is left is for it to hold up in your own games, under your own clock."
    return "We keep going with this one."


def _coach_next(objective: Optional[Mapping[str, Any]], topic: str) -> Optional[Dict[str, Any]]:
    """What the coach wants to do next, in the words the other pages use."""
    text = str((objective or {}).get("what_to_do") or "").strip()
    if not text:
        return None
    teaching = (objective or {}).get("teaching") or {}
    if teaching.get("principle") and teaching.get("lesson_status") != "done":
        # The idea first, the puzzles after (services.area_practice_links).
        return {"text": text, "label": "Learn this idea", "href": "/training/lesson"}
    from services.objective_practice import practice_objective_for

    try:
        practice = practice_objective_for(topic)
    except Exception:                                              # noqa: BLE001
        practice = None
    key = getattr(practice, "topic_key", None) or topic
    return {"text": text, "label": "Practise this", "href": f"/training/pattern/{key}"}
