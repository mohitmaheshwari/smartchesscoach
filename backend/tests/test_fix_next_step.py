"""The day card's next FIX row follows yesterday's answer (Mohit, correction 2).

"A correct answer, a wrong answer or a partially understood concept should
produce different next steps." WELCOME found the three day-2 answers gave a
byte-identical day 3: pick_fix took the week's next item and read nothing.
Now coach memory's answer code on yesterday's FIX row decides:
  wrong          the idea's lesson first, then a FRESH position of the same idea
  right + help   a fresh position of the same idea, on his own; no lesson
  right alone    the NEXT idea's position (another step), and a look back later
A Repair lead that takes the FIX slot keeps the same rule (lead_after_answer).
Each row stores why (reason_code, after).
"""
import re
from datetime import date, datetime, timedelta, timezone

import pytest

from services import answer_memory as am
from services import daily_plan as dp
from tests.test_coaching_relationship_read import UID, _DB

MATE = "habit:gap:missed_tactic:missed_mate"
FORK = "habit:gap:missed_tactic:missed_fork"
LESSON = {"url": "/lessons/checks-first", "topic": "lesson:checks_first"}
DAY2 = date(2026, 12, 16)
DAY3 = date(2026, 12, 17)


def _item(g, m):
    return {"ref": f"{g}:{m}", "game_id": g, "move_number": m, "url": f"/game/{g}?move={m}"}


FILE = {"plan": {"steps": [
    {"key": MATE, "title": "Look for mates", "practice_url": "/training/pattern/missed_tactic",
     "work": {"learn": {"ref": "learn", "url": "/training/pattern/missed_tactic"},
              "find": [_item("g1", 20), _item("g2", 31), _item("g3", 17)], "play": []}},
    {"key": FORK, "title": "Look for forks",
     "work": {"learn": {"ref": "learn", "url": "/learn"}, "find": [_item("g4", 12)], "play": []}},
]}}
WEEK = {"done": {MATE: {"find": ["g1:20"]}}}


def _yesterday(answer=None):
    task = {"id": "fix:find:g1:20", "slot": "fix", "kind": "fix", "action": "open", "plan_action": "find",
            "ref": "g1:20", "url": "/game/g1?move=20", "step_key": MATE,
            "done_at": datetime(2026, 12, 16, 18, tzinfo=timezone.utc)}
    if answer:
        task["answer"] = answer
    return [{"day": DAY2.isoformat(), "tasks": [task]}]


def _fix(answer, lesson=None, week=WEEK):
    return dp.pick_fix(FILE, week, dp.last_fix_answer(_yesterday(answer)), lesson)


def test_the_three_answers_give_three_different_next_steps():
    wrong = _fix("wrong", LESSON)
    helped = _fix("right_with_help")
    alone = _fix("right_alone")
    rows = [wrong, helped, alone]
    assert len({(r["id"], r["title"], r["text"], r["reason_code"], str(r.get("lesson"))) for r in rows}) == 3
    assert [r["reason_code"] for r in rows] == [dp.FIX_AFTER_WRONG, dp.FIX_AFTER_HELP, dp.FIX_AFTER_ALONE]
    for r, code in zip(rows, ("wrong", "right_with_help", "right_alone")):
        assert r["after"] == {"ref": "g1:20", "answer": code, "day": DAY2.isoformat()}   # why, stored
        assert not re.search(r"\d", r["title"] + r["text"])
    # Never the position he just answered, and three different positions:
    # wrong and helped stay on the mate (a fresh one), alone moves on to forks.
    assert all(r["id"] != "fix:find:g1:20" for r in rows)
    assert [r["id"] for r in rows] == ["fix:find:g2:31", "fix:find:g2:31", "fix:find:g4:12"]
    assert [r["step_key"] for r in rows] == [MATE, MATE, FORK]
    assert "lesson" in wrong and "lesson" not in helped


def test_right_alone_moves_on_to_another_idea():
    row = _fix("right_alone")
    assert row["id"] == "fix:find:g4:12" and row["step_key"] == FORK
    assert row["text"].startswith("You found last time's mate on your own, so we move on")
    # No other idea has a position left: the same idea's next one.
    week = {"done": {MATE: {"find": ["g1:20"]}, FORK: {"find": ["g4:12"]}}}
    same = _fix("right_alone", None, week)
    assert same["id"] == "fix:find:g2:31" and same["reason_code"] == dp.FIX_AFTER_ALONE


# A student whose lead is Repair: the lead's step takes the FIX slot
# (STRAND_SLOT), and the answer rule must work inside it.
LEAD_LESSON = {"id": "theme:mate_in_one", "kind": "theme", "action": "lesson", "title": "Mate in one",
               "text": "Your coach's focus.", "url": "/lessons/checks-first", "topic": "lesson:checks_first",
               "drill_url": "/training/theme/mate_in_one", "slot": "fix",
               "objective": "gap:missed_tactic:missed_mate", "reason_code": "objective"}


def _lead(answer, lead=LEAD_LESSON, week=WEEK):
    return dp.lead_after_answer(lead, FILE, week, dp.last_fix_answer(_yesterday(answer)))


def test_a_repair_lead_in_the_fix_slot_keeps_the_answer_rule():
    wrong, helped, alone = _lead("wrong"), _lead("right_with_help"), _lead("right_alone")
    for r, code in zip((wrong, helped, alone), ("wrong", "right_with_help", "right_alone")):
        assert r["slot"] == "fix" and r["objective"] == LEAD_LESSON["objective"]
        assert r["after"] == {"ref": "g1:20", "answer": code, "day": DAY2.isoformat()}
        assert not re.search(r"\d", r["title"] + r["text"])
    # wrong: the lead's lesson first, then a fresh mate from his games.
    assert wrong["reason_code"] == dp.FIX_AFTER_WRONG and wrong["id"] == "fix:find:g2:31"
    assert wrong["lesson"] == {"url": "/lessons/checks-first", "topic": "lesson:checks_first"}
    # helped: a fresh mate, on his own, no lesson.
    assert helped["reason_code"] == dp.FIX_AFTER_HELP and helped["id"] == "fix:find:g2:31"
    assert "lesson" not in helped
    # alone: he moves on to the lead's own step, as built.
    assert alone["reason_code"] == dp.FIX_AFTER_ALONE and alone["id"] == "theme:mate_in_one"
    assert alone["url"] == "/lessons/checks-first"
    # No answer: the lead's row as it was.
    assert _lead(None) == LEAD_LESSON


def test_a_repair_lead_with_no_fresh_position_left():
    week = {"done": {MATE: {"find": ["g1:20", "g2:31", "g3:17"]}}}
    wrong = _lead("wrong", week=week)
    assert wrong["id"] == "theme:mate_in_one" and wrong["lesson"]["url"] == "/lessons/checks-first"
    helped = _lead("right_with_help", week=week)
    assert helped["url"] == "/training/theme/mate_in_one" and "lesson" not in helped   # the drill, alone


def test_a_lead_on_another_idea_or_slot_is_left_as_it_is():
    fork_lead = {**LEAD_LESSON, "id": "theme:fork"}
    assert _lead("wrong", fork_lead) == fork_lead
    new_slot = {**LEAD_LESSON, "slot": "new"}
    assert _lead("wrong", new_slot) == new_slot


def test_build_tasks_keeps_the_answer_row_when_the_lead_takes_the_fix_slot():
    history = _yesterday("right_with_help")
    lead = dp.lead_after_answer(LEAD_LESSON, FILE, WEEK, dp.last_fix_answer(history))
    tasks = dp.build_tasks(FILE, WEEK, history, DAY3, lead_task=lead)
    fix = [t for t in tasks if t["slot"] == "fix"]
    assert len(fix) == 1 and fix[0]["reason_code"] == dp.FIX_AFTER_HELP
    assert fix[0]["objective"] == LEAD_LESSON["objective"] and fix[0]["id"] == "fix:find:g2:31"


def test_wrong_reteaches_the_idea_then_a_fresh_position():
    row = _fix("wrong", LESSON)
    assert row["lesson"] == LESSON                                  # checks-first, via LESSON_FOR_IDEA
    assert row["id"] == "fix:find:g2:31" and row["step_key"] == MATE   # same idea, new position
    assert dp.find_puzzle_id({**row, "slot": "fix"}) == "g2_m31"    # still ticked by the guess
    assert row["text"].startswith("Last time's mate got away from you.")
    # No lesson ready for him: the step's own learn page.
    assert _fix("wrong")["lesson"] == {"url": "/training/pattern/missed_tactic"}


def test_help_asks_for_a_fresh_one_on_his_own_with_no_lesson():
    row = _fix("right_with_help")
    assert row["id"] == "fix:find:g2:31" and "lesson" not in row
    assert row["title"].endswith("on your own.") and "took a hint" in row["text"]
    # A right answer whose help was not measured counts as helped.
    assert _fix("right_unmeasured")["reason_code"] == dp.FIX_AFTER_HELP


def test_when_the_idea_has_no_fresh_position_left():
    week = {"done": {MATE: {"find": ["g1:20", "g2:31", "g3:17"]}}}
    wrong = _fix("wrong", LESSON, week)
    assert wrong["url"] == LESSON["url"] and dp.find_puzzle_id({**wrong, "slot": "fix"}) is None
    helped = _fix("right_with_help", None, week)
    assert helped["url"] == "/training/pattern/missed_tactic" and helped["reason_code"] == dp.FIX_AFTER_HELP


def test_no_answer_known_keeps_the_old_pick():
    assert _fix(None) == dp.pick_fix(FILE, WEEK)
    assert "reason_code" not in _fix(None)


def test_a_move_found_alone_comes_back_as_a_look_back():
    history = _yesterday("right_alone")
    assert dp.pick_look_back(history, DAY2 + timedelta(days=2)) is None      # not yet
    look = dp.pick_look_back(history, DAY2 + timedelta(days=dp.LOOK_BACK_DAYS[0]))
    assert look["of"] == "fix:find:g1:20" and look["kind"] == "fix"
    assert look["url"] == "/game/g1?move=20&find=1" and not re.search(r"\d", look["title"])
    # A wrong or helped answer is not "learned": no look back for it.
    assert dp.pick_look_back(_yesterday("wrong"), DAY2 + timedelta(days=5)) is None


@pytest.mark.asyncio
async def test_the_answer_codes_come_from_coach_memory():
    db = _DB()
    t0 = datetime(2026, 12, 16, 18, tzinfo=timezone.utc)
    db.coaching_topics.docs.append({"user_id": UID, "topic_key": "missed_tactic", "events": [
        {"type": "practised_with_help", "surface": am.FIND_SURFACE, "answer": "right_with_help",
         "ref": {"kind": "solve_attempt", "id": "g1_m20"}, "at": t0},
        {"type": "introduced", "surface": "theme_drill", "answer": "right_alone",
         "ref": {"kind": "solve_attempt", "id": "g1_m20"}, "at": t0 - timedelta(days=1)}]})
    out = await dp.fix_answers(db, UID, _yesterday())
    assert out[0]["tasks"][0]["answer"] == "right_with_help"      # only the FIX surface counts
    assert dp.last_fix_answer(out)["answer"] == "right_with_help"


def test_build_tasks_stores_the_reason_on_the_day():
    history = _yesterday("wrong")
    history[0]["tasks"][0]["next_lesson"] = LESSON                # with_fix_lesson put it there
    tasks = dp.build_tasks(FILE, WEEK, history, DAY3)
    fix = next(t for t in tasks if t["slot"] == "fix")
    assert fix["reason_code"] == dp.FIX_AFTER_WRONG and fix["lesson"] == LESSON
    shown = dp.payload({"day": DAY3.isoformat(), "tasks": tasks}, [], DAY3)["tasks"]
    assert next(t for t in shown if t["slot"] == "fix")["lesson"] == LESSON


@pytest.mark.asyncio
async def test_a_wrong_answer_gets_its_lesson_on_the_history_row(monkeypatch):
    async def link(db, uid, pick):
        return {**pick, "lesson": LESSON} if pick["id"] == "theme:mate_in_one" else pick
    monkeypatch.setattr(dp, "lesson_link", link)
    out = await dp.with_fix_lesson(None, UID, _yesterday("wrong"))
    assert dp.last_fix_answer(out)["lesson"] == LESSON
    assert await dp.with_fix_lesson(None, UID, _yesterday("right_with_help")) == _yesterday("right_with_help")
