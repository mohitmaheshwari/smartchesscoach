"""A student's answer, kept in the coach's memory (coaching_topics).

Milestone 1, Step 3, part M (Mohit, 16 Dec): every answer reaches the EXISTING
coach memory and can change the next decision; finishing an activity is not
understanding. No new store: one function writes every kind of answer, with
the curriculum's own rule (curriculum_map.learning_steps) deciding what one
answer proves.

  record_answer   any answer: find the better move, calculation test, probe,
                  an AI lesson step. The caller names the topic.
  find_answered   "find the better move" in Game Review: filed under the idea
                  the stored move missed (move_observations.tactic_tags).
  calc_answered, probe_answered, position_answered, lesson_answered
                  the calculation test, probe answers, the first move from an
                  own-game position in Play with Coach, the endgame lesson.

Evidence level, carried on every event as its `answer` code:

  right_alone       right on the first try, and the help state was MEASURED as none
  right_with_help   right, with a hint or the answer shown first
  right_unmeasured  right, but whether help was shown is not recorded (defect 8):
                    counted as helped, so it can never make an idea "known"
  wrong             wrong on the first try
  completed         finished, with nothing graded (a lesson page walked through)

What one answer proves comes from learning_steps, unchanged: only the
ALONE_MIN_CORRECT-th fresh right first answer with no help is
`shown_independently` (the student knows the idea); a fresh right answer
RECALL_AFTER later is `recalled`; anything else is practice. Each surface
counts its own answers, so a theme drill and Game Review never add up to one
proof by accident.

Never raises: not remembering is no reason to fail the answer.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

logger = logging.getLogger(__name__)

RIGHT_ALONE = "right_alone"
RIGHT_WITH_HELP = "right_with_help"
RIGHT_UNMEASURED = "right_unmeasured"
WRONG = "wrong"
COMPLETED = "completed"
ANSWER_CODES = (RIGHT_ALONE, RIGHT_WITH_HELP, RIGHT_UNMEASURED, WRONG, COMPLETED)

# The help state as practice_assistance names it (branch puzzle-help-recorded).
# "none" is the only value that lets a right answer count as alone.
HELP_NONE = "none"
# "coach_game": Play with Coach is assisted practice by rule (Milestone 1
# Step 3): the coach is there, so a right move in it never proves "alone".
# "stop_cued": a Watch with Coach stop. The board stops there, which tells the
# student something is about to happen, so a right move at a stop is prompted:
# with help, never alone (Mohit, Step 6: prompted answers are not independent
# evidence; coordinator approved, 16 Dec).
HELP_STOP_CUED = "stop_cued"
HELP_GIVEN = ("hint", "answer", "idea_named", "coach_game", HELP_STOP_CUED)
# Every help code an event may carry (coaching_relationship.make_event `help`).
HELP_CODES = (HELP_NONE,) + HELP_GIVEN

FIND_SURFACE = "game_review_find"


def evidence_level(correct: Optional[bool], help_state: Any) -> str:
    """The answer code for one answer. `help_state`: "none", a kind of help,
    or anything else for "not measured"."""
    if correct is None:
        return COMPLETED
    if not correct:
        return WRONG
    if help_state == HELP_NONE:
        return RIGHT_ALONE
    if help_state in HELP_GIVEN:
        return RIGHT_WITH_HELP
    return RIGHT_UNMEASURED


def _student_zone():
    """The day card's zone (daily_plan.DEFAULT_TZ): "a later day" is the day the card counts in."""
    from services.daily_plan import DEFAULT_TZ, zone
    return zone(DEFAULT_TZ)


def _aware(value: Any) -> Optional[datetime]:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    return None


def earlier_answers(doc: Optional[Mapping[str, Any]], surface: str) -> List[Dict[str, Any]]:
    """This surface's earlier answers on the topic, in learning_steps' shape
    ({puzzle_id, correct, at, assisted}), read back from the events this
    module wrote. One row per item: a retry of the same item is not a new
    first answer (record_once keeps one event per type and item)."""
    out: List[Dict[str, Any]] = []
    seen: set = set()
    for ev in (doc or {}).get("events") or []:
        code = ev.get("answer")
        if ev.get("surface") != surface or code not in ANSWER_CODES or code == COMPLETED:
            continue
        item = str((ev.get("ref") or {}).get("id") or "")
        at = _aware(ev.get("at"))
        if not item or at is None or item in seen:
            continue
        seen.add(item)
        out.append({"puzzle_id": item, "correct": code.startswith("right"), "at": at,
                    "assisted": code in (RIGHT_WITH_HELP, RIGHT_UNMEASURED)})
    return out


async def record_answer(db, user_id: str, topic_key: str, *, item_id: str, correct: Optional[bool],
                        help_state: Any, surface: str, ref_kind: str,
                        now: Optional[datetime] = None,
                        concepts: Optional[Sequence[str]] = None,
                        keep_retry_with_more_help: bool = False,
                        keep_new_result_on_a_later_day: bool = False) -> List[str]:
    """Write what one answer proves to the topic. Returns the event types written.

    `item_id` names the position or step answered (it is the event's ref id),
    so a second answer to the same item is a retry, never a fresh proof.
    keep_new_result_on_a_later_day: a retry whose result differs from the last
    one kept, on a later day, is kept (record_once's new_result_day)."""
    try:
        from services import coaching_relationship as cr
        from services.curriculum_map import learning_steps

        if not user_id or not cr.valid_topic(topic_key) or not item_id:
            return []
        now = _aware(now) or datetime.now(timezone.utc)
        code = evidence_level(correct, help_state)
        doc = await db[cr.COLLECTION].find_one({"user_id": user_id, "topic_key": topic_key},
                                               {"_id": 0, "events": 1})
        events = list((doc or {}).get("events") or [])
        if code == COMPLETED:
            steps = ["practice_completed"]
        else:
            earlier = earlier_answers(doc, surface)
            steps = learning_steps(earlier, str(item_id), bool(correct), now,
                                   assisted=code in (RIGHT_WITH_HELP, RIGHT_UNMEASURED))
        if "introduced" in steps and any(e.get("type") in cr.LEARNING_EVENTS for e in events):
            # Introduced once per topic, whoever introduced it first.
            steps = [s for s in steps if s != "introduced"]
        ref = {"kind": ref_kind, "id": str(item_id)[:200]}
        helped = True if code in (RIGHT_WITH_HELP, RIGHT_UNMEASURED) else False if code == RIGHT_ALONE else None
        written: List[str] = []
        for step in steps:
            ev = await cr.record_once(db, user_id, topic_key, step, surface, ref=ref, now=now,
                                      answer=code, assisted=helped, concepts=list(concepts or []) or None,
                                      help=help_state if help_state in HELP_CODES else None,
                                      help_is_new=keep_retry_with_more_help,
                                      new_result_day=_student_zone() if keep_new_result_on_a_later_day else None)
            if ev is not None:
                written.append(step)
        # Step 9C: the same answer may be a checking item of a suspected
        # objective. Its own try: a vote that fails never loses the answer.
        try:
            from services.coaching_objective import answer_voted
            await answer_voted(db, user_id, item_id, correct, help_state, now)
        except Exception:                                      # noqa: BLE001
            logger.exception("objective vote skipped for %s", user_id)
        return written
    except Exception:                                          # noqa: BLE001
        logger.exception("answer not kept in coach memory for %s", user_id)
        return []


# --------------------------------------------------------------------------
# Find the better move (Game Review, puzzle id "<game>_m<move>")
# --------------------------------------------------------------------------
def is_find_puzzle(puzzle_id: Any) -> bool:
    gid, sep, num = str(puzzle_id or "").rpartition("_m")
    return bool(gid and sep and num.isdigit())


def missed_ideas(tags: Sequence[Mapping[str, Any]]) -> List[str]:
    """The ideas the stored move missed: a MISSED tag says the engine's move
    was that tactic and the played move was not (services/tactic_tags.py).
    The idea name is idea_knowledge's, so the day card and this agree."""
    from services.idea_knowledge import idea_key

    keys = {idea_key(t) for t in tags or () if t.get("kind") == "missed"}
    return sorted(k for k in keys if k)


def own_game_move_again(played_uci: Any, puzzle: Optional[Mapping[str, Any]]) -> bool:
    """Is this answer the very move he played in his game at this position,
    a move the stored analysis measured as losing at least MIN_NAMING_GAP_CP
    to the best move? Then it is wrong by the grader's own rule (a move is
    right when within MIN_NAMING_GAP_CP of the answer) with no new search.

    The game move is the admission verdict's played_move_uci, which the
    builder checked legal on this board and matched to the game's PGN
    (verified_puzzle_admission). The loss is the stored cp_loss of that same
    analysed move (verified_puzzle_runtime._resolve_imported). Coordinator,
    16 Dec (m5 D_progression 5.1)."""
    from services.fast_eval_service import MIN_NAMING_GAP_CP

    if not played_uci or not puzzle:
        return False
    game_move = (puzzle.get("verified_admission") or {}).get("played_move_uci")
    try:
        loss = float(puzzle.get("cp_loss"))
    except (TypeError, ValueError):
        return False
    return bool(game_move) and str(played_uci) == str(game_move) and loss >= MIN_NAMING_GAP_CP


# A puzzle with no verified category is labelled calculation_depth by default
# (verified_puzzle_runtime: `broad_category or "calculation_depth"`). That is a
# fallback, not evidence the position tested calculation, so no answer is
# filed under it from here; the calculation test and the board-move probe
# keep crediting calculation (coordinator, 16 Dec, m5 D_progression 5.2).
UNVERIFIED_DEFAULT_TOPIC = "calculation_depth"


async def find_topics(db, user_id: str, puzzle_id: str, fen: Any, pattern: Any) -> List[str]:
    """Which topics a Game Review answer belongs to.

    The move is found by its exact position (fen_before), falling back to the
    stored move number; never by ply (move_observation_deriver.py stores ply
    swapped). Each missed idea the curriculum teaches becomes its lesson topic,
    "lesson:theme:<idea>", the topic the theme drill already writes to. A move
    with no missed tactic is filed under its review pattern (the game topic),
    so the answer is still remembered; but never under the unverified
    calculation_depth default (UNVERIFIED_DEFAULT_TOPIC): then no game topic,
    and an AI-lesson step, if any, keeps the answer alone."""
    from services import coaching_relationship as cr
    from services.curriculum_map import curriculum_map

    game_id, _, num = str(puzzle_id).rpartition("_m")
    obs = None
    if fen:
        obs = await db.move_observations.find_one(
            {"user_id": user_id, "game_id": game_id, "fen_before": fen}, {"_id": 0, "tactic_tags": 1})
    if obs is None and num.isdigit():
        obs = await db.move_observations.find_one(
            {"user_id": user_id, "game_id": game_id, "move_number": int(num)}, {"_id": 0, "tactic_tags": 1})
    ideas = curriculum_map()
    topics = [f"lesson:theme:{k}" for k in missed_ideas((obs or {}).get("tactic_tags") or [])
              if f"theme:{k}" in ideas]
    if topics:
        return topics
    fallback = cr.counted_topic(pattern) if pattern else ""
    if fallback == UNVERIFIED_DEFAULT_TOPIC:
        return []
    return [fallback] if fallback and cr.valid_topic(fallback) else []


def plan_step_topic(step_key: Any) -> str:
    """The coach-memory topic of a plan habit step, "habit:<kind>:<pattern>:<sub>"
    (player_coach_plan._problem_step), or "" for any other step. Same parse as
    player_plan_week.cannot_count.

    No calculation_depth guard here: that guard (find_topics) is for a
    puzzle's fallback label, which is not evidence. A plan step is the
    coach's own choice, so its answers count under its pattern, calculation
    included (coordinator, 17 Dec; no PROBLEMS step uses it today)."""
    from services import coaching_relationship as cr

    parts = str(step_key or "").split(":")
    if len(parts) < 4 or parts[0] != "habit":
        return ""
    topic = cr.counted_topic(parts[2])
    return topic if cr.valid_topic(topic) else ""


async def fix_step_topic(db, user_id: str, puzzle_id: str) -> str:
    return plan_step_topic((await fix_row(db, user_id, puzzle_id)).get("step_key"))


async def fix_row(db, user_id: str, puzzle_id: str) -> Dict[str, Any]:
    """The plan step's topic when this find puzzle is a day card FIX row.

    The FIX row ("Find the better move in one of your games") is the
    student's main daily answer, and it is set for one plan step
    (daily_plan.pick_fix: id "fix:find:<game>:<move>", step_key). The move
    itself may carry no missed tactic and no verified pattern, so find_topics
    can return nothing and the answer was kept only in puzzle_attempts
    (WELCOME, journey-9g day 1, 17 Dec). One indexed read (dp_user_day) of
    his last FIX_DAYS days, newest first: a row is answered on its day or
    soon after. Returns the row, or {}."""
    game_id, _, move = str(puzzle_id).rpartition("_m")
    if not game_id or not move.isdigit():
        return ""
    task_id = f"fix:find:{game_id}:{move}"
    try:
        cursor = db.daily_plans.find({"user_id": user_id}, {"_id": 0, "day": 1, "tasks": 1}).sort("day", -1).limit(FIX_DAYS)
        async for doc in cursor:
            for task in doc.get("tasks") or []:
                if task.get("id") == task_id:
                    return dict(task)
    except Exception:                                          # noqa: BLE001
        # Not knowing the row is no reason to lose the answer: find_topics keeps it.
        logger.warning("fix row not read for %s", user_id)
    return {}


FIX_DAYS = 14


AI_LESSON_SURFACE = "ai_lesson"


async def _ai_lesson_steps(db, user_id: str, puzzle_id: str) -> List[Dict[str, str]]:
    """The open AI-lesson steps this find puzzle belongs to, [{topic_key,
    item_id}]. Empty when the AI lessons are not in this build."""
    try:
        from services.ai_lessons import lesson_items_for_puzzle
    except ImportError:
        return []
    try:
        found = await lesson_items_for_puzzle(db, user_id, puzzle_id)
    except Exception:                                          # noqa: BLE001
        # This read now runs BEFORE the answer is written, because it also
        # decides the help state. So its failure must not take the answer with
        # it: before, it ran last and a failure cost only the lesson's copy.
        # Losing the whole answer would be a worse bug than missing a step.
        logger.exception("AI lesson steps not read for %s", user_id)
        return []
    return [s for s in found or []
            if s.get("topic_key") and s.get("item_id")]


async def find_answered(db, user_id: str, attempt: Mapping[str, Any],
                        puzzle: Mapping[str, Any], asked_first: bool = False,
                        hint_used: bool = False) -> Dict[str, List[str]]:
    """Keep one Game Review "find the better move" answer. Returns {topic:
    event types written}. Never raises.

    Help by construction (coordinator, 16 Dec): "Find the better move" shows
    only the position, the move played and a board with no arrows before the
    guess (components/review/FindFirst.jsx; LabV2 hides the coach's words and
    the review while finding first). So the FIRST answer to a position sent
    with `asked_first` had no help: right_alone or wrong. Any later answer to
    the same position comes after the review showed the better move: helped.
    The review's own practice sends no `asked_first`, and its answer card is
    on screen, so its answers keep the stored help state (not measured).
    Not known here: whether the student had opened this game's review before.

    One exception to "asked_first means alone": when the position is a step of
    an AI lesson, that page shows the lesson's own question under the need's
    title, so the idea IS named and the answer is `idea_named`. The page still
    sends asked_first; the server decides. Precedence, strongest first: a retry
    (answer), the hint opened (hint), a lesson step on screen (idea_named),
    then asked_first (none)."""
    try:
        puzzle_id = str(attempt.get("puzzle_id") or "")
        if not is_find_puzzle(puzzle_id):
            return {}
        correct = bool(attempt.get("correct"))
        if (attempt.get("grade_result") or {}).get("engine_checked") is False:
            # A miss no engine checked: the find page shows "wrong", but a
            # false "wrong" in memory would send the coach back to
            # re-explaining (coordinator, 16 Dec). Not kept, unless it is
            # the very move he played in that game, which the stored
            # analysis already measured as a loss.
            if not own_game_move_again(attempt.get("played_uci"), puzzle):
                return {}
            correct = False
        tries = await db.puzzle_attempts.count_documents({"user_id": user_id, "puzzle_id": puzzle_id})
        measurement = attempt.get("measurement") or {}
        help_state = measurement.get("assistance")
        # Read once: the steps decide the help state AND take the second write
        # at the end of this function. Two reads would be the same answer asked
        # for twice.
        lesson_steps = await _ai_lesson_steps(db, user_id, puzzle_id)
        row = await fix_row(db, user_id, puzzle_id)
        if tries > 1:
            # A retry: the review showed the better move after the first guess.
            help_state = "answer"
        elif row.get("retry"):
            # The day card set it as a retry of a position he has seen
            # (daily_plan._fresh_or_retry): the answer-revealed rule.
            help_state = "answer"
        elif hint_used:
            # The page reported the hint was opened before the guess: help,
            # even on a first guess asked for first (ai-lesson-builder).
            help_state = "hint"
        elif lesson_steps:
            # An AI lesson step is on screen, and the lesson names the idea in
            # its title (ai_lessons.py: "title" is the need_title, carried into
            # the step payload). 565dc4884's rule is that a page naming the
            # idea is help, never alone -- that commit predates this path, so
            # it did not cover it, and the page sent asked_first regardless.
            # Decided by the coordinator, 16 Dec, on Mohit's Step 6b: the
            # recorded assistance level reflects what the student actually
            # received. So the idea was named, whether or not the hint was
            # opened.
            help_state = "idea_named"
        elif asked_first:
            help_state = HELP_NONE
        out: Dict[str, List[str]] = {}
        # A day card FIX answer is kept under its plan step's topic, once: the
        # coach set it for that step. Any other find keeps find_topics.
        step_topic = plan_step_topic(row.get("step_key"))
        topics = [step_topic] if step_topic else await find_topics(
            db, user_id, puzzle_id, puzzle.get("fen"), puzzle.get("pattern_type"))
        for topic in topics:
            # A retry on a later day with another result is kept (R148 gate run 3:
            # D3 wrong, D4 right, and the D4 answer was dropped as the same event).
            out[topic] = await record_answer(db, user_id, topic, item_id=puzzle_id, correct=correct,
                                             help_state=help_state, surface=FIND_SURFACE,
                                             ref_kind="solve_attempt", now=attempt.get("at"),
                                             keep_new_result_on_a_later_day=True)
        # The same position may be a step of an AI lesson (lesson:ai:<need>,
        # services/ai_lessons.py, part L): the answer is kept there too, under
        # the step's item id, so the lesson sees the step done.
        for step in lesson_steps:
            out[step["topic_key"]] = await record_answer(
                db, user_id, step["topic_key"], item_id=step["item_id"], correct=correct,
                help_state=help_state, surface=AI_LESSON_SURFACE, ref_kind="lesson",
                now=attempt.get("at"))
        return out
    except Exception:                                          # noqa: BLE001
        logger.exception("find answer not kept for %s", user_id)
        return {}


# --------------------------------------------------------------------------
# Watch with Coach: the student's own move at a stop of their own game
# --------------------------------------------------------------------------

WATCH_SURFACE = "watch_stop"
# A /try verdict that counts as finding the move (try_move.judge_try tiers).
WATCH_RIGHT_TIERS = ("best", "good")
# The help a Watch stop can give before the move, least first (Step 6b):
#   stop_cued   the board stopped and asked, naming no idea ("What would you play here?");
#   idea_named  the stop named the idea: its "A known trap" label;
#   hint        the stop named a move to think about: "Why not take?" / "Why didn't you play Qxb2?";
#   answer      a second try at a stop already answered, after its lines were shown.
WATCH_HELP_ORDER = (HELP_STOP_CUED, "idea_named", "hint", "answer")


def watch_stop_help(kinds: Any) -> str:
    """The least help this stop gave, from what the page shows for its kinds
    (WatchWithCoach.jsx STOP_KIND labels; the first beat is only a question)."""
    kinds = set(kinds or ())
    if "looks_free" in kinds:
        return "hint"
    if "known_trap" in kinds or "their_gift" in kinds:
        return "idea_named"      # "Your opponent just moved ... Is there something here for you?"
    return HELP_STOP_CUED


def watch_help(kinds: Any, shown: Any = None, retry: bool = False, hinted_retry: bool = False) -> str:
    """The help kept for a Watch try: the more of what the page says it showed
    and what the stop itself shows (an older page sends nothing), and "answer"
    for a retry. A second try in the same visit after the coach's hint, with no
    lines shown, is "hint" (Step 7: a hint before the answer)."""
    if hinted_retry:
        return "hint"
    if retry:
        return "answer"
    floor = watch_stop_help(kinds)
    if shown in WATCH_HELP_ORDER and WATCH_HELP_ORDER.index(shown) > WATCH_HELP_ORDER.index(floor):
        return str(shown)
    return floor


def _same_position(a: Any, b: Any) -> bool:
    """Same pieces, side to move, castling and en passant; move counters ignored,
    since a stop's FEN and the stored analysis's need not agree on them."""
    return str(a or "").split()[:4] == str(b or "").split()[:4] and bool(str(a or "").strip())


async def watch_stop_ideas(db, user_id: str, game_id: str, fen: Any) -> List[str]:
    """The curriculum ideas the student's stored move at this position missed.

    Found by position in the game's own move_observations, never by ply (the
    stored ply is swapped). Only ideas the curriculum teaches as a theme, so
    the topic is the one the theme drill writes to ("lesson:theme:<idea>").
    A stop whose move missed no proved idea gives nothing: never a guess, and
    never the unverified calculation_depth default."""
    from services.curriculum_map import curriculum_map

    if not user_id or not game_id or not fen:
        return []
    rows = await db.move_observations.find(
        {"user_id": user_id, "game_id": game_id},
        {"_id": 0, "fen_before": 1, "tactic_tags": 1},
    ).to_list(length=400)
    row = next((r for r in rows if _same_position(r.get("fen_before"), fen)), None)
    if row is None:
        return []
    ideas = curriculum_map()
    return [k for k in missed_ideas(row.get("tactic_tags") or []) if f"theme:{k}" in ideas]


def _line_was_shown(doc: Optional[Mapping[str, Any]], item_id: str) -> bool:
    return any(ev.get("type") == "line_shown" and ev.get("surface") == WATCH_SURFACE
               and (ev.get("ref") or {}).get("id") == item_id
               for ev in (doc or {}).get("events") or [])


async def watch_line_shown(db, user_id: str, game_id: str, ply: Any, fen: Any,
                           now: Optional[datetime] = None) -> Dict[str, bool]:
    """"Show me" at a stop of the student's own game, before any try: keep that
    the lines were shown, under each idea the stop proved, so a later first try
    there is kept as help "answer". No answer code and no lifecycle state.
    Returns {topic: written}. Never raises."""
    try:
        from services import coaching_relationship as cr

        if not game_id or str(game_id).startswith("model:"):
            return {}
        now = _aware(now) or datetime.now(timezone.utc)
        ref = {"kind": "game_move", "id": f"{game_id}:{ply}"}
        out: Dict[str, bool] = {}
        for idea in await watch_stop_ideas(db, user_id, game_id, fen):
            topic = f"lesson:theme:{idea}"
            out[topic] = await cr.record_once(db, user_id, topic, "line_shown", WATCH_SURFACE,
                                              ref=ref, now=now) is not None
        return out
    except Exception:                                          # noqa: BLE001
        logger.exception("watch line shown not kept for %s", user_id)
        return {}


async def watch_answered(db, user_id: str, game_id: str, ply: Any, fen: Any, tier: Any,
                         kinds: Any = (), shown: Any = None,
                         now: Optional[datetime] = None,
                         hinted_retry: bool = False) -> Dict[str, List[str]]:
    """Keep one move a student tried at a Watch stop of their own game, with the
    help he had before it (watch_help). Returns {topic: event types written}.
    Never raises.

    Always helped: a stop is a cue at the least. So a Watch answer is
    right_with_help or wrong, never right_alone, and can never prove the idea
    is known. A try at a stop he answered before (a later visit; the page takes
    one move per stop and then shows the lines) is a retry, and so is a try after "Show me" showed the lines (watch_line_shown): help "answer"."""
    try:
        from services import coaching_relationship as cr

        if not game_id or str(game_id).startswith("model:"):
            return {}
        correct = str(tier or "") in WATCH_RIGHT_TIERS
        item_id = f"{game_id}:{ply}"
        out: Dict[str, List[str]] = {}
        for idea in await watch_stop_ideas(db, user_id, game_id, fen):
            topic = f"lesson:theme:{idea}"
            doc = await db[cr.COLLECTION].find_one({"user_id": user_id, "topic_key": topic},
                                                   {"_id": 0, "events": 1})
            shown_lines = _line_was_shown(doc, item_id)
            before = sum(1 for a in earlier_answers(doc, WATCH_SURFACE) if a["puzzle_id"] == item_id)
            retry = bool(before) or shown_lines
            # Only this visit's first try came before: the hint is all the help there was.
            hinted = hinted_retry and not shown_lines and before <= 1
            help_state = watch_help(kinds, shown, retry, hinted_retry=hinted)
            out[topic] = await record_answer(db, user_id, topic, item_id=item_id, correct=correct,
                                             help_state=help_state, surface=WATCH_SURFACE,
                                             ref_kind="game_move", now=now,
                                             keep_retry_with_more_help=True)
        return out
    except Exception:                                          # noqa: BLE001
        logger.exception("watch answer not kept for %s", user_id)
        return {}


async def watch_follow_ups(db, user_id: str, game_id: str,
                           stops: Sequence[Mapping[str, Any]]) -> List[Dict[str, str]]:
    """"Try one like it" at the end of a Watch session: one theme drill link per
    idea the student's own stops proved, the same ideas watch_answered files
    answers under. A session that proved none gets none. Never raises."""
    try:
        from services.curriculum_map import curriculum_map

        ideas = curriculum_map()
        seen: List[str] = []
        for stop in stops or ():
            if not stop.get("is_user"):
                continue
            for idea in await watch_stop_ideas(db, user_id, game_id, stop.get("fen")):
                if idea not in seen:
                    seen.append(idea)
        return [{"idea": k, "title": ideas[f"theme:{k}"].title,
                 "url": f"/training/theme/theme-{k}?count=1"} for k in seen]
    except Exception:                                          # noqa: BLE001
        logger.exception("watch follow-ups not built for %s", user_id)
        return []


# --------------------------------------------------------------------------
# Develop: the calculation test and the diagnostic probes
# --------------------------------------------------------------------------
CALC_SURFACE = "calculation_test"
CALC_TOPIC = "calculation_depth"
PROBE_SURFACE = "probe"
# A probe item's task -> the topic it tells the coach about.
PROBE_TOPICS = {
    "opponent_reply": "opponent_threats",       # "what will they play?"
    "board_move": CALC_TOPIC,                   # find the move in a position
    "concept_discrimination": "pattern_recognition",  # is this idea here, yes or no
}


async def calc_answered(db, user_id: str, row: Mapping[str, Any],
                        now: Optional[datetime] = None) -> List[str]:
    """Keep one calculation-test line (routes/calculation_test.py). Right means
    the idea was found AND the line held up (found_the_idea and sound_through);
    anything less is wrong. The page shows nothing about the answer before the
    line is sent (CalculationTest.jsx), so the help state is none; a second
    line on the same position is a retry by the item rule."""
    found, sound = row.get("found_the_idea"), row.get("sound_through")
    if found is None and sound is None:
        return []
    return await record_answer(db, user_id, CALC_TOPIC, item_id=str(row.get("position_id") or ""),
                               correct=bool(found) and bool(sound), help_state=HELP_NONE,
                               surface=CALC_SURFACE, ref_kind="solve_attempt",
                               now=now or row.get("created_at"))


async def probe_answered(db, user_id: str, doc: Mapping[str, Any],
                         now: Optional[datetime] = None) -> List[str]:
    """Keep one graded probe answer (routes/diagnostic.py /probe/answer).
    Skipped and ungradable answers say nothing. A hint the page showed is
    help; a second answer to an item comes after its accepted answers were
    shown, so it is helped too. The item's concept ids ride along."""
    verdict = doc.get("verdict")
    topic = PROBE_TOPICS.get(str(doc.get("task") or ""))
    if verdict not in ("correct", "incorrect") or not topic:
        return []
    if int(doc.get("retry_index") or 0) > 0:
        help_state = "answer"
    elif doc.get("hint_shown"):
        help_state = "hint"
    else:
        help_state = HELP_NONE
    return await record_answer(db, user_id, topic, item_id=str(doc.get("item_id") or ""),
                               correct=verdict == "correct", help_state=help_state,
                               surface=PROBE_SURFACE, ref_kind="diagnostic_attempt",
                               now=now, concepts=doc.get("row_ids") or None)


# --------------------------------------------------------------------------
# Play with Coach from a position of the student's own game
# --------------------------------------------------------------------------
POSITION_SURFACE = "pwc_position"
# The engine check runs only for a move outside the accepted set (one search,
# ~0.35 s). Slower than this, or no engine, means nobody checked: nothing is written.
POSITION_GRADE_TIMEOUT_S = 5.0


def _as_good_as_the_answer(fen: str, answer_uci: str, played_uci: str) -> Optional[bool]:
    """The find page's own engine rule (verified_puzzle_runtime): one search,
    within MIN_NAMING_GAP_CP of the answer. None: nobody checked."""
    import chess

    from services.verified_puzzle_runtime import _as_good_as_the_answer as same_rule

    return same_rule(chess.Board(fen), answer_uci, played_uci)


def _grade_with_engine(puzzle: Optional[Mapping[str, Any]], best: str, fen: str, played: str) -> Optional[bool]:
    """Blocking: the find page's engine step (grade_resolved_puzzle's
    _as_good_as_the_answer against its primary answer). True / False, or None
    when no engine answered."""
    primary = str((puzzle or {}).get("best_move_uci") or best)
    return _as_good_as_the_answer(fen, primary, played)


async def grade_like_find(db, user_id: str, item: str, fen: str, best: str, played: str) -> Optional[bool]:
    """Grade a move on a game position exactly as "Find the better move" does
    (verified_puzzle_runtime.grade_resolved_puzzle): right when it is in the
    position's accepted set, else when one engine search scores it within
    MIN_NAMING_GAP_CP (50) of the stored answer. The engine's first choice
    flips between searches, so an exact match on best_move_uci would grade
    the same move right one day and wrong the next. Same answer, same grade,
    on both surfaces.

    None when no engine answered or it took too long: nothing is written. The
    find page grades that case wrong on screen (pre-existing); a false "wrong"
    in the coach's memory would send the coach back to re-explaining
    (coordinator, 16 Dec)."""
    import asyncio

    from services.verified_puzzle_runtime import resolve_verified_puzzle

    puzzle = await resolve_verified_puzzle(db, item, user_id=user_id)
    if puzzle and puzzle.get("fen") != fen:
        puzzle = None
    accepted = set(((puzzle or {}).get("verified_admission") or {}).get("acceptable_moves_uci") or [])
    if played == best or played in accepted:
        return True
    try:
        verdict = await asyncio.wait_for(asyncio.to_thread(_grade_with_engine, puzzle, best, fen, played),
                                         timeout=POSITION_GRADE_TIMEOUT_S)
    except asyncio.TimeoutError:
        verdict = None
    if verdict is None and own_game_move_again(played, puzzle):
        # His own game move again: wrong by the stored analysis, as on the
        # find page.
        return False
    if verdict is None:
        logger.info("first move of %s not graded: no engine result", item)
    return verdict


async def position_answered(db, user_id: str, session: Mapping[str, Any], first_uci: str,
                            now: Optional[datetime] = None) -> Dict[str, List[str]]:
    """The first move of a Play with Coach game started from one of his own
    positions (PWC with practice_mode and source_game_id). The position was
    chosen for the better move at that point of that game: the stored row at
    the same fen_before. The first move is graded as the find page grades it
    (grade_like_find). Always assisted (help state "coach_game"): Play with
    Coach is practice with the coach, never proof of "alone". Opening practice
    is not this (it has its own line) and is left out. Never raises."""
    try:
        if not session.get("practice_mode") or session.get("opening_practice"):
            return {}
        game_id = str(session.get("source_game_id") or "")
        start = (session.get("fen_history") or [None])[0]
        if not game_id or not start or not first_uci:
            return {}
        doc = await db.game_analyses.find_one({"game_id": game_id},
                                              {"_id": 0, "stockfish_analysis.move_evaluations": 1})
        evals = ((doc or {}).get("stockfish_analysis") or {}).get("move_evaluations") or []
        row = next((m for m in evals if m.get("fen_before") == start and not m.get("is_opponent_move")), None)
        best = (row or {}).get("best_move_uci")
        if not row or not best or row.get("move_number") is None:
            return {}
        item = f"{game_id}_m{row['move_number']}"
        correct = await grade_like_find(db, user_id, item, start, str(best), str(first_uci))
        if correct is None:
            return {}
        out: Dict[str, List[str]] = {}
        for topic in await find_topics(db, user_id, item, start, row.get("cognitive_gap")):
            out[topic] = await record_answer(db, user_id, topic, item_id=item,
                                             correct=correct, help_state="coach_game",
                                             surface=POSITION_SURFACE, ref_kind="pwc_session", now=now)
        return out
    except Exception:                                          # noqa: BLE001
        logger.exception("position answer not kept for %s", user_id)
        return {}


# --------------------------------------------------------------------------
# The routed endgame lesson (/endgames/:category/:lesson)
# --------------------------------------------------------------------------
LESSON_SURFACE = "endgame_lesson"


def endgame_topic(descriptor: Mapping[str, Any]) -> str:
    """The coach-memory topic of an endgame lesson. A lesson the curriculum
    teaches as a skill-tree idea is its lesson topic, "lesson:skill:<id>", the
    topic the curriculum's look back already reads. A lesson with no skill in
    the tree (10 of the 20 on 16 Dec) is still remembered, under
    "lesson:endgame:<category>:<lesson>". "" when there is no valid key."""
    from services import coaching_relationship as cr
    from services.curriculum_map import curriculum_map

    skill = str(descriptor.get("skill_id") or "")
    if skill and f"skill:{skill}" in curriculum_map():
        topic = f"lesson:skill:{skill}"
    else:
        topic = "lesson:endgame:" + str(descriptor.get("id") or "").replace("/", ":")
    return topic if cr.valid_topic(topic) else ""


async def lesson_answered(db, user_id: str, session: Mapping[str, Any], item: Mapping[str, Any], *,
                          correct: bool, reasoning_consistent: Optional[bool], measured: bool,
                          now: Optional[datetime] = None) -> List[str]:
    """One graded move of the routed endgame lesson, kept in coach memory.

    Right means the move AND its reason (when one was asked) were right: a
    right move for a wrong reason is not understanding. The page shows "The
    idea" above the board on every position (PersonalizedLessonWorkspace.jsx),
    so every answer is with help (help state "idea_named"): this lesson alone
    never makes an idea known. A position the grader could not check
    (`measured` False) is not an answer and writes nothing. Each position is
    one item, so a repeat visit is practice. Never raises."""
    try:
        descriptor = session.get("descriptor") or {}
        if descriptor.get("kind") != "endgame" or session.get("delivery_mode") == "blind_diagnostic":
            return []
        if not measured:
            return []
        topic = endgame_topic(descriptor)
        if not topic:
            return []
        right = bool(correct) and reasoning_consistent is not False
        return await record_answer(db, user_id, topic, item_id=str(item.get("item_id") or ""),
                                   correct=right, help_state="idea_named",
                                   surface=LESSON_SURFACE, ref_kind="lesson", now=now)
    except Exception:                                          # noqa: BLE001
        logger.exception("lesson answer not kept for %s", user_id)
        return []


# --------------------------------------------------------------------------
# Where he stands on one idea: six states, six coaching decisions
# --------------------------------------------------------------------------
# Mohit, 16 Dec: the same student and objective with six different answer
# histories must get six different decisions. This is the STATE only, from
# evidence; which activity and which position is the AI step's choice
# (services/ai_lessons, smartchesscoach-86).
NO_EVIDENCE = "no_evidence"          # nothing, or too little to say
SOLID_ALONE = "solid_alone"          # done alone (the curriculum's rule)
WITH_HELP = "with_help"              # right only with help so far
STRUGGLING = "struggling"            # wrong on STEP_BACK_AFTER_WRONG positions
SLIPPED = "slipped"                  # done alone, then the latest fresh answer wrong
USED_IN_GAMES = "used_in_games"      # found in his own rated games after learning it
STATES = (NO_EVIDENCE, SOLID_ALONE, WITH_HELP, STRUGGLING, SLIPPED, USED_IN_GAMES)
DECISIONS = {
    NO_EVIDENCE: "establish_understanding",
    SOLID_ALONE: "harder_unseen_position",
    WITH_HELP: "same_idea_less_help",
    STRUGGLING: "worked_example",
    SLIPPED: "revisit_idea",
    USED_IN_GAMES: "move_on_check_later",
}
# Found at least this often in his rated games after learning it, and at least
# as often as missed (idea_knowledge's own bar for "he uses it").
USED_IN_GAMES_MIN = 2


def learning_state(standing: Any, rows: Sequence[Mapping[str, Any]], *,
                   games_found: int = 0, games_missed: int = 0,
                   looks_done: Sequence[Any] = ()) -> Dict[str, Any]:
    """Pure: which of the six states, from evidence.

    `standing`: curriculum_map.standing_from_attempts over the same answers,
    so the coach and the day card (load_standings) never tell two stories.
    `rows`: the answers (curriculum_map.memory_answer_rows shape), for the
    evidence. `games_found` / `games_missed`: found_in_games.

    Order: slipped first (recency beats the rest, even after he used it in
    games); then used in games; then struggling; then done alone; then with
    help; else no evidence. "Done alone" is the curriculum's rule
    (ALONE_MIN_CORRECT fresh unaided right answers), and "slipped" its
    needs_reinforcement (the latest fresh unaided answer, wrong, after that)."""
    from services.coaching_relationship import STEP_BACK_AFTER_WRONG
    from services.curriculum_map import RECALL_AFTER, look_back_due_date

    rows = sorted((r for r in rows if r.get("at") is not None), key=lambda r: r["at"])
    first: Dict[str, Mapping[str, Any]] = {}
    for r in rows:
        first.setdefault(str(r.get("puzzle_id")), r)
    firsts = list(first.values())
    wrong = [r for r in firsts if not r.get("correct")]
    alone = [r for r in firsts if r.get("correct") and not r.get("assisted")]
    helped = [r for r in firsts if r.get("correct") and r.get("assisted")]
    established = getattr(standing, "established_at", None)
    used = games_found >= USED_IN_GAMES_MIN and games_found >= games_missed
    if established is not None and getattr(standing, "needs_reinforcement", False):
        state = SLIPPED
    elif used:
        state = USED_IN_GAMES
    elif established is None and len(wrong) >= STEP_BACK_AFTER_WRONG:
        state = STRUGGLING
    elif established is not None:
        state = SOLID_ALONE
    elif helped:
        state = WITH_HELP
    else:
        state = NO_EVIDENCE
    due = None
    if state in (USED_IN_GAMES, SOLID_ALONE, SLIPPED) and standing is not None:
        when = look_back_due_date(standing, list(looks_done))
        due = when.isoformat() if when else None
        if due is None and state == USED_IN_GAMES:
            # Used in games and no planned look back left (or none planned):
            # check again RECALL_AFTER after the last answer.
            due = (rows[-1]["at"] + RECALL_AFTER).date().isoformat() if rows else None
    last_alone = alone[-1] if alone else None
    last_helped = helped[-1] if helped else None
    return {
        "state": state,
        "decision": DECISIONS[state],
        "evidence": {
            "seen_items": [str(r.get("item") or r.get("puzzle_id")) for r in firsts],
            "right_alone": len(alone),
            "right_with_help": len(helped),
            "wrong_positions": len(wrong),
            "last_answer_at": rows[-1]["at"].isoformat() if rows else None,
            "last_right_alone_item": (str(last_alone.get("item") or last_alone.get("puzzle_id"))
                                      if last_alone else None),
            "last_help_surface": (last_helped.get("surface") if last_helped else None),
            "established_at": established.isoformat() if established else None,
            "games_found": int(games_found or 0),
            "games_missed": int(games_missed or 0),
            "look_back_due": due,
        },
    }


def found_in_games(topic_key: str, games: Sequence[Mapping[str, Any]],
                   obs_rows: Sequence[Mapping[str, Any]], since: Any) -> Tuple[int, int]:
    """(found, missed) chances for the topic in his rated imported games
    played after `since` (his first learning event). Coach games and games
    the platform marks unrated never count (coaching_relationship.
    independent_game); only the chance fields the coach already reads
    (chance_outcome) decide."""
    from services import coaching_relationship as cr

    since = _aware(since)
    if since is None:
        return 0, 0
    after = [g for g in games or () if cr.independent_game(g)
             and (cr._when(g.get("played_at_utc") or g.get("played_at")) or since) > since]
    found = missed = 0
    for c in cr.chances(topic_key, after, obs_rows):
        if not c.get("independent"):
            continue
        if c.get("outcome") == "handled":
            found += 1
        elif c.get("outcome") == "missed":
            missed += 1
    return found, missed


def _topic_standing(doc: Optional[Mapping[str, Any]], rows: Sequence[Mapping[str, Any]]) -> Any:
    """The curriculum's standing over these answers. A "done alone" event
    with no answer row behind it (a checkpoint game with the coach) still
    counts as done alone, as knows_idea reads it (proves_knowing: never one
    from a page that named the idea first); a fresh unaided answer after it
    can then still be a slip."""
    from services.coaching_relationship import proves_knowing
    from services.curriculum_map import StudentState, standing_from_attempts

    st = standing_from_attempts(rows)
    if st.established_at is not None:
        return st
    knows = sorted(t for t in (_aware(e.get("at")) for e in (doc or {}).get("events") or ()
                               if proves_knowing(e) and not e.get("answer")) if t)
    if not knows:
        return st
    st.established_at = knows[0]
    st.state = StudentState.CAN_DO_ALONE
    seen: set = set()
    fresh = []
    for r in sorted((r for r in rows if r.get("at") is not None), key=lambda r: r["at"]):
        pid = r.get("puzzle_id")
        if pid not in seen and not r.get("assisted") and r["at"] > st.established_at:
            fresh.append(r)
        seen.add(pid)
    st.needs_reinforcement = bool(fresh) and not fresh[-1].get("correct")
    return st


# The order in which a game topic's lessons speak for it: one lesson slipped
# says more than another done alone; any lesson done alone means he knows the
# idea (knows_idea's rule); then struggling, then help.
_IDEA_ORDER = (SLIPPED, USED_IN_GAMES, SOLID_ALONE, STRUGGLING, WITH_HELP, NO_EVIDENCE)


def idea_state(topic_key: str, topics: Sequence[Mapping[str, Any]], *,
               games: Sequence[Mapping[str, Any]] = (),
               obs_rows: Sequence[Mapping[str, Any]] = (),
               looks_done: Sequence[Any] = ()) -> Dict[str, Any]:
    """learning_state for a topic the coach talks about: the topic itself and
    the lessons that teach it (coaching_relationship.lessons_for; for
    missed_tactic: mate in one, free piece, fork, skewer). The lesson that
    says the most decides (_IDEA_ORDER), and its evidence is returned with
    its key. Game use is counted on the topic's own chance field, when it
    has one, from the first time he practised any of them."""
    from services import coaching_relationship as cr
    from services.curriculum_map import memory_answer_rows

    keys = [str(topic_key or "")] + [k for k in cr.lessons_for(topic_key) if k != topic_key]
    by_key = memory_answer_rows(topics, keys)
    docs = {str(d.get("topic_key")): d for d in topics or () if d.get("topic_key") in keys}
    parts = []
    for k in keys:
        rows = by_key.get(k, [])
        st = _topic_standing(docs.get(k), rows)
        parts.append((k, st, rows, learning_state(st, rows, looks_done=looks_done)))
    starts = [p[1].first_practised or p[1].established_at for p in parts]
    since = min((t for t in starts if t), default=None)
    found = missed = 0
    if since is not None and cr.chance_field_exists(topic_key):
        found, missed = found_in_games(topic_key, games, obs_rows, since)
    k, st, rows, _ = min(parts, key=lambda p: _IDEA_ORDER.index(p[3]["state"]))
    out = learning_state(st, rows, games_found=found, games_missed=missed, looks_done=looks_done)
    out["evidence"]["topic_key"] = k
    return out


WATCH_THEME_PREFIX = "lesson:theme:"
WATCH_OPEN = "open"         # answered, only wrong so far (watch_memory only; not one of STATES)


def watch_memory(topics: Sequence[Mapping[str, Any]]) -> Dict[str, str]:
    """{idea: learning state} for every theme idea in this student's coach memory, read
    only, for Watch to choose which moments of a game to teach (Step 8, point 5, Mohit
    16 Dec: "Existing coach memory records outcomes and influences subsequent decisions").
    The idea is the theme key ("fork", "hanging_piece"), the same one watch_answered files
    Watch answers under. An idea with nothing to read is left out. Never raises."""
    out: Dict[str, str] = {}
    try:
        for doc in topics or ():
            key = str(doc.get("topic_key") or "")
            if not key.startswith(WATCH_THEME_PREFIX):
                continue
            got = topic_learning_state(key, topics)
            state = got["state"]
            if state == NO_EVIDENCE and got["evidence"]["wrong_positions"]:
                # Wrong so far and never right: too little for learning_state to call it
                # struggling (STEP_BACK_AFTER_WRONG), but the idea is open, not unknown.
                state = WATCH_OPEN
            if state != NO_EVIDENCE:
                out[key[len(WATCH_THEME_PREFIX):]] = state
    except Exception:                                          # noqa: BLE001
        logger.exception("watch memory not read")
    return out


def topic_learning_state(topic_key: str, topics: Sequence[Mapping[str, Any]], *,
                         games: Sequence[Mapping[str, Any]] = (),
                         obs_rows: Sequence[Mapping[str, Any]] = (),
                         game_topic: Optional[str] = None,
                         looks_done: Sequence[Any] = ()) -> Dict[str, Any]:
    """learning_state for one coach-memory topic, from the topics alone (the
    same rows load_standings reads for a curriculum idea). `game_topic`: the
    game topic whose chances count as using it (e.g. missed_tactic for
    lesson:theme:fork); none, no game evidence."""
    from services.curriculum_map import memory_answer_rows

    rows = memory_answer_rows(topics, [topic_key]).get(topic_key, [])
    doc = next((d for d in topics or () if d.get("topic_key") == topic_key), None)
    standing = _topic_standing(doc, rows)
    found = missed = 0
    if game_topic and rows:
        found, missed = found_in_games(game_topic, games, obs_rows, standing.first_practised)
    return learning_state(standing, rows, games_found=found, games_missed=missed, looks_done=looks_done)
