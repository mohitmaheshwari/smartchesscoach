"""The plan's week: which step he works on this week, and the Sunday verdict
on last week's step (kept -> the next step; not yet -> the same step again).

Mohit, 2026-11-13: "track if they are following the plan and make more
changes on new weaknesses, that's the product". The plan file is a cache
rebuilt after every game, so without this the week's step could change after
any game. This collection is STATE (one row per player per week), written once
per week by the first build of that week, never rebuilt.

Verdicts, each from his own games, no invented thresholds:
  - an OPENING step is checked exactly: we know every game in which he reached
    the line as that side. Kept = reached it in at least OPENING_MIN_REACHED
    games of the week and never played the habit move; not yet = played it;
    no chance = did not reach the line enough.
  - a HABIT step is checked since the step started, with the same test as
    Progress (player_coach_habit.change_state against his rate before the
    step): kept only when that test says "kept" or "better". One clean week is
    not proof (no count of chances exists for a habit).
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence

logger = logging.getLogger(__name__)

COLLECTION = "player_plan_weeks"
OPENING_MIN_REACHED = 2

# The one habit step whose chances coach memory counts on the very same rows
# (destination_safety_exact). Its verdict comes from coach memory's judge(),
# so Home 3's week line and this card read one counter (§33, 14 Dec).
PIECE_SAFETY_STEP = "habit:gap:piece_safety:destination_safety_exact"
KING_ATTACK_STEP = "habit:gap:king_safety:ignored_king_attack"
CHANCE_ROW_FIELDS = {"_id": 0, "game_id": 1, "ply": 1, "move_number": 1, "color": 1,
                     "destination_safety_exact.eligible": 1, "destination_safety_exact.outcome": 1}
# judge() verdict -> this card's status. "improving" (most chances kept, a
# bigger share than before the step) and "resolved" are kept, as the old
# rate test's "better" was. "applied" without enough chances to say
# "improving" is too few to tell, like "no_chance": one clean week is not
# proof. Repeated or mixed (and not improving) is "not yet".
_JUDGE_STATUS = {"improving": "kept", "resolved": "kept", "repeated": "not_yet", "mixed": "not_yet",
                 "applied": "no_chance", "no_chance": "no_chance"}

VERDICT_WORDS = {
    "kept": "Last week's step: kept. On to the next one.",
    "not_yet": "Last week's step showed up again. One more week, with fresh positions.",
    "no_chance": "Last week your games did not give that step enough chances. Same step this week.",
}
# A step kept mid-week moves the plan on at once (Mohit, 17 Dec: switch_step),
# so VERDICT_WORDS["kept"] is true then too. Only when every other step is
# already kept does the step stay, and then nothing "next" is promised.
KEPT_NO_NEXT_WORDS = "Last week's step: kept."
# Said instead of the verdict's words when last week's step no longer exists.
REPLACED_WORDS = "Last week's step is no longer in your plan, so this week has a new one."
# A habit step has no count of chances, only of games since it began
# (habit_verdict, min_games): "no chance" there means too few games, and
# saying "your games did not give it enough chances" was untrue (2026-11-16).
HABIT_TOO_FEW_WORDS = "Not enough games since this step began to tell yet. Same step this week."
# A habit step whose chances no stored field counts (king_safety today: the
# threat fields count any attacked piece, so they are "their threats"). Its
# old test was fewer mistake-labelled games, which is absence, never progress.
# Never "kept"; the step stays (coordinator-approved words, 15 Dec).
CANNOT_COUNT_WORDS = "Your games cannot show this one yet, so we keep this step."


def cannot_count(step_key: Any) -> bool:
    """A plan habit step (coach_plan_service.PROBLEMS, "gap:<topic>:...")
    whose topic coach memory has no chance field for."""
    from services import coach_plan_service as cp
    from services import coaching_relationship as cr

    key = str(step_key or "")
    parts = key.split(":")
    if len(parts) < 4 or parts[0] != "habit" or parts[1] != "gap" or key[len("habit:"):] not in cp.PROBLEMS:
        return False
    return not cr.chance_field_exists(cr.counted_topic(parts[2]))


def verdict_words(week_row: Mapping[str, Any]) -> str:
    v = week_row["verdict"]
    if v.get("replaced"):
        return REPLACED_WORDS
    if cannot_count(week_row.get("previous_step_key")):
        # Also for a row stored before this rule with "kept" in it.
        return CANNOT_COUNT_WORDS
    if v["status"] == "no_chance" and str(week_row.get("previous_step_key") or "").startswith("habit:"):
        return HABIT_TOO_FEW_WORDS
    if v["status"] == "kept" and v.get("no_next"):
        return KEPT_NO_NEXT_WORDS
    return VERDICT_WORDS[v["status"]]


def gone_step(plan: Optional[Mapping[str, Any]], key: Optional[str]) -> bool:
    """An opening step whose habit no longer exists in the player file.

    Only openings: a habit step that drops out of the top three still comes
    back from its snapshot (by design). An opening habit can vanish outright
    (2026-11-16: habits now need one shared better move), and then the step
    teaches a position that is not a habit. Plans built before `opening_keys`
    existed say nothing, so nothing is gone."""
    keys = (plan or {}).get("opening_keys")
    if key == KING_ATTACK_STEP and plan is not None:
        # The king-attack step is the exception to "a habit step comes back
        # from its snapshot". Its evidence can be withdrawn, not just ranked
        # lower: rows labelled before the label had to show the engine going
        # at the king no longer count (cognitive_gap_subtypes.
        # king_label_is_backed). A week locked on them showed "Not answering an
        # attack on the king" all week on S11's R148 gate, on four moves where
        # nothing went at his king. When the live plan does not have it, it is
        # gone.
        return not any(s.get("key") == key for s in plan.get("steps") or [])
    return bool(key) and str(key).startswith("opening:") and keys is not None and key not in keys


def week_bounds(week_start: str) -> tuple:
    start = datetime.fromisoformat(week_start).replace(tzinfo=timezone.utc)
    return start, start + timedelta(days=7)


def _when(value: Any) -> Optional[datetime]:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def opening_verdict(step_key: str, games_in_week: Sequence[Mapping[str, Any]],
                    first_rows: Mapping[str, Sequence[Mapping[str, Any]]]) -> Dict[str, Any]:
    """`step_key` = opening:<side>:<line>:<idea>. `first_rows`: game_id -> the
    first plies of its move_evaluations (move, fen_before, is_opponent_move)."""
    from services.player_coach_file import _idea, OPENING_LAST_MOVE

    _, side, line, idea = step_key.split(":", 3)
    reached = slipped = 0
    for g in games_in_week:
        if g.get("user_color") != side:
            continue
        rows = list(first_rows.get(g["game_id"]) or [])
        family = " ".join(str(r.get("move") or "") for r in rows[:2]).strip()
        if family != line:
            continue
        reached += 1
        for r in rows:
            fen = r.get("fen_before") or ""
            parts = fen.split()
            if r.get("is_opponent_move") or len(parts) < 6:
                continue
            try:
                if int(parts[5]) > OPENING_LAST_MOVE:
                    continue
            except ValueError:
                continue
            if _idea(str(r.get("move") or "")) == idea:
                slipped += 1
                break
    if slipped:
        status = "not_yet"
    elif reached >= OPENING_MIN_REACHED:
        status = "kept"
    else:
        status = "no_chance"
    return {"status": status, "measured": {"reached": reached, "slipped": slipped}}


def piece_safety_verdict(games_since: Sequence[Mapping[str, Any]], games_before: Sequence[Mapping[str, Any]],
                         chance_rows: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    """The piece-safety step judged by coach memory's own rule on its own
    rows: chances since the step began, against the chances before it."""
    from services import coaching_relationship as cr

    v = cr.judge(cr.chances("piece_safety", games_since, chance_rows),
                 cr.chances("piece_safety", games_before, chance_rows))
    return {"status": _JUDGE_STATUS[v["verdict"]],
            "measured": {"counter": "coach_memory", "verdict": v["verdict"], "games_since": len(games_since),
                         **{k: v[k] for k in ("chances", "handled", "missed", "games")}}}


def habit_verdict(step_key: str, started: Optional[datetime], baseline: Optional[Mapping[str, Any]],
                  games_since: Sequence[Mapping[str, Any]], observations: Iterable[Mapping[str, Any]],
                  chance_rows: Optional[Sequence[Mapping[str, Any]]] = None,
                  games_before: Sequence[Mapping[str, Any]] = ()) -> Dict[str, Any]:
    from services import coach_plan_service as cp
    from services.player_coach_habit import change_state

    if step_key == PIECE_SAFETY_STEP and chance_rows is not None:
        return piece_safety_verdict(games_since, games_before, chance_rows)
    if cannot_count(step_key):
        return {"status": "no_chance", "cannot_count": True, "measured": {"games_since": len(games_since)}}

    qid = step_key.split(":", 1)[1]
    ids = {g["game_id"] for g in games_since}
    hits = {o["game_id"] for o in observations if o.get("game_id") in ids and cp.quality_id(o) == qid}
    rate = (baseline or {}).get("rate")
    state = change_state(len(hits), len(ids), rate, min_games=5, hits_then=(baseline or {}).get("hit_games"))
    status = "kept" if state in ("kept", "better") else ("no_chance" if state == "waiting" else "not_yet")
    return {"status": status, "measured": {"games_since": len(ids), "hit_games": len(hits), "rate_before": rate,
                                           "state": state}}


def decide(prev: Optional[Mapping[str, Any]], verdict: Optional[Mapping[str, Any]],
           steps: Sequence[Mapping[str, Any]], kept_keys: Iterable[str],
           prev_gone: bool = False) -> Optional[Mapping[str, Any]]:
    """This week's step: last week's again unless it was kept or no longer
    exists (`prev_gone`, see gone_step); otherwise the best-ranked step not
    already kept."""
    kept = set(kept_keys)
    if prev and verdict and verdict.get("status") != "kept" and not prev_gone:
        same = next((s for s in steps if s.get("key") == prev.get("step_key")), None)
        return same or prev.get("step")
    for s in steps:
        if s.get("key") and s["key"] not in kept and (not prev or s["key"] != prev.get("step_key")):
            return s
    return steps[0] if steps else None


def apply_week(plan: Optional[Dict[str, Any]], week_row: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """Put the week's step first in the plan, marked this week, and attach last
    week's verdict. The step stays fixed all week whatever the ranking does."""
    if not plan or not week_row.get("step"):
        return plan
    key = week_row["step_key"]
    if gone_step(plan, key):
        # A row written before the opening habit vanished: the plan's own
        # order stands, and nothing is said about last week.
        return plan
    steps = [s for s in plan["steps"] if s.get("key") != key]
    live = next((s for s in plan["steps"] if s.get("key") == key), None)
    week_step = dict(live or week_row["step"])
    for s in steps:
        s.pop("this_week", None)
    week_step["this_week"] = True
    plan = dict(plan)
    plan["steps"] = ([week_step] + steps)[:len(plan["steps"]) or 1]
    v = week_row.get("verdict")
    status = "no_chance" if v and not v.get("replaced") and cannot_count(week_row.get("previous_step_key")) \
        else (v or {}).get("status")
    plan["last_week"] = ({"status": status, "words": verdict_words(week_row)} if v else None)
    return plan


# --------------------------------------------------------------------------
# reading and writing (one row per player per week; written once)
# --------------------------------------------------------------------------
def _games_in(games: Sequence[Mapping[str, Any]], start: datetime, end: datetime) -> List[Mapping[str, Any]]:
    return [g for g in games if g.get("is_analyzed") and (t := _when(g.get("played_at_utc"))) and start <= t < end]


def _verdict_for(prev: Mapping[str, Any], games: Sequence[Mapping[str, Any]],
                 first_rows: Mapping[str, Sequence[Mapping[str, Any]]],
                 observations: Sequence[Mapping[str, Any]],
                 chance_rows: Optional[Sequence[Mapping[str, Any]]] = None) -> Optional[Dict[str, Any]]:
    key = prev.get("step_key") or ""
    start, end = week_bounds(prev["week_start"])
    if key.startswith("opening:"):
        # Counted from when the step was set, as a habit step is: a game played
        # before the step existed cannot show the student using it
        # (coordinator, 17 Dec). A step carried over keeps its first start.
        started = max(start, _when(prev.get("step_started")) or start)
        return opening_verdict(key, _games_in(games, started, end), first_rows)
    if key.startswith("habit:"):
        started = _when(prev.get("step_started")) or start
        before = _games_in(games, datetime.min.replace(tzinfo=timezone.utc), started)
        return habit_verdict(key, started, prev.get("baseline"), _games_in(games, started, end), observations,
                             chance_rows=chance_rows, games_before=before)
    return None


#: A week row older than this is not "last week": Mohit's seven-day rule for
#: ongoing coaching updates.
CARRY_DAYS = 7


def carried_from_last_week(prev: Mapping[str, Any], week_start: str) -> bool:
    """May this week carry `prev`'s step? Only when `prev` is from the seven
    days before `week_start`. ensure_week finds the newest older row with no
    date bound, so a student away for a month had his step from a month ago
    carried, with a verdict across the gap (R148: S10's newest row was 16 Nov).
    An older row means a fresh decide from today's plan. A date that does not
    parse is not carried either."""
    try:
        gap = datetime.fromisoformat(str(week_start)[:10]) - datetime.fromisoformat(str(prev.get("week_start"))[:10])
    except (TypeError, ValueError):
        return False
    return timedelta(0) < gap <= timedelta(days=CARRY_DAYS)


def build_row(user_id: str, week_start: str, plan: Optional[Mapping[str, Any]], prev: Optional[Mapping[str, Any]],
              history: Sequence[Mapping[str, Any]], games: Sequence[Mapping[str, Any]],
              first_rows: Mapping[str, Sequence[Mapping[str, Any]]], observations: Sequence[Mapping[str, Any]],
              habit_baseline: Optional[Mapping[str, Any]], now: datetime,
              chance_rows: Optional[Sequence[Mapping[str, Any]]] = None) -> Optional[Dict[str, Any]]:
    steps = list((plan or {}).get("steps") or [])
    if not steps:
        return None
    if prev and not carried_from_last_week(prev, week_start):
        prev = None
    verdict = _verdict_for(prev, games, first_rows, observations, chance_rows) if prev else None
    kept = kept_keys(history, prev, verdict)
    prev_gone = bool(prev) and gone_step(plan, prev.get("step_key"))
    step = decide(prev, verdict, steps, kept, prev_gone=prev_gone)
    if not step:
        return None
    if verdict and prev_gone and verdict.get("status") != "kept":
        verdict = {**verdict, "replaced": True}
    same = bool(prev and step.get("key") == prev.get("step_key"))
    return {
        "user_id": user_id, "week_start": week_start,
        **(_carried_step(prev, step) if same else new_step_fields(step, habit_baseline, now)),
        "verdict": verdict,
        "previous_step_key": (prev or {}).get("step_key"),
        "created_at": now,
    }


def refreshed_verdict(row: Mapping[str, Any], prev: Optional[Mapping[str, Any]], games: Sequence[Mapping[str, Any]],
                      first_rows: Mapping[str, Sequence[Mapping[str, Any]]],
                      observations: Sequence[Mapping[str, Any]],
                      chance_rows: Optional[Sequence[Mapping[str, Any]]] = None) -> Optional[Dict[str, Any]]:
    """A "too few games" verdict judged again once more of last week's games
    are analysed. 2026-11-16: Mohit's row was written at 08:43 UTC while
    analysis was paused, so four of his eight games counted and the card said
    there were not enough; with seven analysed the same rule says the step
    showed up again.

    "not_yet" and "kept" replace it (R148: a habit that became "resolved" or
    "improving" mid-week kept saying "too few games" until the week ended,
    against the rule that the plan updates live). A "not_yet" keeps the
    step; a "kept" moves the plan on at once (switch_step). Another
    "no_chance" changes nothing."""
    v = row.get("verdict") or {}
    if v.get("status") != "no_chance" or v.get("replaced") or not prev:
        return None
    if prev.get("step_key") != row.get("step_key"):
        return None
    new = _verdict_for(prev, games, first_rows, observations, chance_rows)
    if new and new.get("status") in ("not_yet", "kept"):
        return new
    return None


def kept_keys(history: Sequence[Mapping[str, Any]], prev: Optional[Mapping[str, Any]],
              verdict: Optional[Mapping[str, Any]]) -> List[str]:
    """Steps already kept: every row's verdict on its previous step, plus the
    step this verdict keeps. Sunday (build_row) and mid-week (switch_step)
    read it the same way."""
    kept = [h["step_key"] for h in history if (h.get("verdict_on_step") or {}).get("status") == "kept"]
    if prev and verdict and verdict.get("status") == "kept":
        kept.append(prev["step_key"])
    return kept


def new_step_fields(step: Mapping[str, Any], habit_baseline: Optional[Mapping[str, Any]],
                    now: datetime) -> Dict[str, Any]:
    """The row fields for a step that starts now, on Sunday or mid-week."""
    key = step.get("key")
    return {"step_key": key, "step": {k: v for k, v in step.items() if k != "this_week"},
            "step_started": now,
            "baseline": habit_baseline if str(key or "").startswith("habit:") else None}


def _carried_step(prev: Mapping[str, Any], step: Mapping[str, Any]) -> Dict[str, Any]:
    return {"step_key": step.get("key"), "step": {k: v for k, v in step.items() if k != "this_week"},
            "step_started": prev.get("step_started"), "baseline": prev.get("baseline")}


def switch_step(row: Mapping[str, Any], prev: Mapping[str, Any], verdict: Mapping[str, Any], plan,
                history: Sequence[Mapping[str, Any]], habit_baseline: Optional[Mapping[str, Any]],
                now: datetime) -> Dict[str, Any]:
    """The $set for a row whose carried step was just judged again.

    Mohit, 17 Dec: when a habit is kept mid-week, the next step appears at
    once, not on Sunday. The same picker as Sunday (decide) chooses it, from
    the same kept list. The row's verdict stays the verdict on the old step,
    so next Sunday's history still lists it kept. A "not_yet" keeps the step;
    a "kept" with no other step left keeps it too, marked `no_next`."""
    out: Dict[str, Any] = {"verdict": dict(verdict), "verdict_refreshed_at": now}
    if verdict.get("status") != "kept":
        return out
    steps = list((plan or {}).get("steps") or [])
    step = decide(prev, verdict, steps, kept_keys(history, prev, verdict)) if steps else None
    if not step or not step.get("key") or step.get("key") == row.get("step_key"):
        out["verdict"]["no_next"] = True
        return out
    out.update(new_step_fields(step, habit_baseline, now))
    out["replaced_mid_week"] = {"step_key": row.get("step_key"), "at": now}
    return out


def _chance_query(user_id: str, prev: Optional[Mapping[str, Any]],
                  games: Sequence[Mapping[str, Any]]) -> Optional[Dict[str, Any]]:
    """The read for the piece-safety step's chance rows, or None when last
    week's step is not that step (then nothing is read)."""
    if not prev or prev.get("step_key") != PIECE_SAFETY_STEP:
        return None
    ids = [g["game_id"] for g in games if g.get("is_analyzed") and g.get("game_id")]
    if not ids:
        return None
    return {"user_id": user_id, "game_id": {"$in": ids}, "destination_safety_exact.eligible": True}


async def _chance_rows(db, user_id: str, prev, games) -> Optional[List[Mapping[str, Any]]]:
    """None (the old rate test) when the read is not needed or fails."""
    query = _chance_query(user_id, prev, games)
    if query is None:
        return None
    try:
        return await db.move_observations.find(query, CHANCE_ROW_FIELDS).to_list(None)
    except Exception as exc:                                   # noqa: BLE001
        logger.warning("plan week: chance rows unread (%s)", str(exc)[:160])
        return None


def _chance_rows_sync(db, user_id: str, prev, games) -> Optional[List[Mapping[str, Any]]]:
    query = _chance_query(user_id, prev, games)
    if query is None:
        return None
    try:
        return list(db.move_observations.find(query, CHANCE_ROW_FIELDS))
    except Exception as exc:                                   # noqa: BLE001
        logger.warning("plan week: chance rows unread (%s)", str(exc)[:160])
        return None


def _as_history(h: Mapping[str, Any]) -> Dict[str, Any]:
    return {"step_key": h.get("previous_step_key"), "verdict_on_step": h.get("verdict")}


async def ensure_week(db, user_id: str, week_start: str, plan, games, first_rows, observations,
                      habit_baseline, now: Optional[datetime] = None) -> Optional[Mapping[str, Any]]:
    now = now or datetime.now(timezone.utc)
    row = await db[COLLECTION].find_one({"user_id": user_id, "week_start": week_start}, {"_id": 0})
    if row:
        if (row.get("verdict") or {}).get("status") == "no_chance":
            prev = await db[COLLECTION].find_one({"user_id": user_id, "week_start": {"$lt": week_start}}, {"_id": 0},
                                                 sort=[("week_start", -1)])
            new = refreshed_verdict(row, prev, games, first_rows, observations,
                                    await _chance_rows(db, user_id, prev, games))
            if new:
                history = [_as_history(h) for h in await db[COLLECTION].find(
                    {"user_id": user_id}, {"_id": 0, "verdict": 1, "previous_step_key": 1}).to_list(200)]
                fields = switch_step(row, prev, new, plan, history, habit_baseline, now)
                await db[COLLECTION].update_one({"user_id": user_id, "week_start": week_start}, {"$set": fields})
                row = {**row, **fields}
        return row
    prev = await db[COLLECTION].find_one({"user_id": user_id, "week_start": {"$lt": week_start}}, {"_id": 0},
                                         sort=[("week_start", -1)])
    history = await db[COLLECTION].find({"user_id": user_id}, {"_id": 0, "step_key": 1, "verdict": 1,
                                                               "previous_step_key": 1}).to_list(200)
    history = [{"step_key": h.get("previous_step_key"), "verdict_on_step": h.get("verdict")} for h in history]
    new = build_row(user_id, week_start, plan, prev, history, games, first_rows, observations, habit_baseline, now,
                    chance_rows=await _chance_rows(db, user_id, prev, games))
    if not new:
        return None
    await db[COLLECTION].update_one({"user_id": user_id, "week_start": week_start}, {"$setOnInsert": new}, upsert=True)
    return await db[COLLECTION].find_one({"user_id": user_id, "week_start": week_start}, {"_id": 0})


def ensure_week_sync(db, user_id: str, week_start: str, plan, games, first_rows, observations,
                     habit_baseline, now: Optional[datetime] = None) -> Optional[Mapping[str, Any]]:
    now = now or datetime.now(timezone.utc)
    row = db[COLLECTION].find_one({"user_id": user_id, "week_start": week_start}, {"_id": 0})
    if row:
        if (row.get("verdict") or {}).get("status") == "no_chance":
            prev = db[COLLECTION].find_one({"user_id": user_id, "week_start": {"$lt": week_start}}, {"_id": 0},
                                           sort=[("week_start", -1)])
            new = refreshed_verdict(row, prev, games, first_rows, observations,
                                    _chance_rows_sync(db, user_id, prev, games))
            if new:
                history = [_as_history(h) for h in db[COLLECTION].find(
                    {"user_id": user_id}, {"_id": 0, "verdict": 1, "previous_step_key": 1})]
                fields = switch_step(row, prev, new, plan, history, habit_baseline, now)
                db[COLLECTION].update_one({"user_id": user_id, "week_start": week_start}, {"$set": fields})
                row = {**row, **fields}
        return row
    prev = db[COLLECTION].find_one({"user_id": user_id, "week_start": {"$lt": week_start}}, {"_id": 0},
                                   sort=[("week_start", -1)])
    history = [{"step_key": h.get("previous_step_key"), "verdict_on_step": h.get("verdict")}
               for h in db[COLLECTION].find({"user_id": user_id}, {"_id": 0, "verdict": 1, "previous_step_key": 1})]
    new = build_row(user_id, week_start, plan, prev, history, games, first_rows, observations, habit_baseline, now,
                    chance_rows=_chance_rows_sync(db, user_id, prev, games))
    if not new:
        return None
    db[COLLECTION].update_one({"user_id": user_id, "week_start": week_start}, {"$setOnInsert": new}, upsert=True)
    return db[COLLECTION].find_one({"user_id": user_id, "week_start": week_start}, {"_id": 0})
