"""Ask your coach on Home 1 (ASK_YOUR_COACH_HOME1_scope.md, signed 17 Dec).

Point 3: an answer that names his weakness carries today's practice for it,
added in code (the chat may not prescribe). Point 4: coach memory keeps that
he asked and what he was given, in coaching_topics, no new store. Point 6: the
limit's words with no game on the board.
"""
import asyncio
from datetime import datetime, timezone
from pathlib import Path

import pytest

from services import coach_chat as cc
from services import coaching_relationship as cr
from services import daily_plan as dp
from services.coaching_conversation import StudentContext
from tests.test_coaching_relationship_read import UID, _DB

SAFETY = StudentContext(current_objective={"topic_key": "piece_safety", "title": "Keep your pieces safe"})
FIX = {"id": "fix:find:g1:20", "slot": "fix", "kind": "fix", "plan_action": "find", "ref": "g1:20",
       "title": "Find the better move in one of your games.", "url": "/game/g1?move=20&find=1",
       "step_key": "habit:gap:piece_safety:destination_safety_exact"}
LEAD = {"id": "theme:hanging_piece", "slot": "new", "title": "Hanging pieces", "url": "/lessons/x",
        "objective": "piece_safety", "lead": True}
FORK_NEW = {"id": "theme:fork", "slot": "new", "title": "Fork", "url": "/lessons/fork", "topic_key": "fork"}
# The shape daily_plan really writes (S11 copy, 17 Dec): the idea is only in the id.
FORK_REAL = {"id": "theme:fork", "kind": "theme", "title": "Fork", "action": "puzzles",
             "topic": "theme-fork", "count": 6, "reason_code": "in_games", "slot": "new",
             "url": "/training/theme/theme-fork?count=6&from=today"}
KING_FIX = {**FIX, "id": "fix:find:G-S11-03:23", "step_key": "habit:gap:king_safety:ignored_king_attack"}


def test_with_no_day_card_on_home_the_step_is_the_topics_own_drill():
    # The other Home has no day card (DayCard mounts only in the coach panel),
    # so "See today's plan" would point at nothing there.
    assert cc.practice_step([], "missed_tactic", day_card=False) == {
        "kind": "pattern", "id": None, "label": "Practise it: Spotting what you can win",
        "href": "/training/pattern/missed_tactic"}
    assert cc.practice_step([], "missed_tactic", day_card=True)["kind"] == "plan"
    # a topic with no drill: a game with the coach, never a dead end
    assert cc.practice_step([], "time_management", day_card=False)["href"] == "/play-with-coach"
    # a real row still comes first
    assert cc.practice_step([FORK_REAL], "missed_tactic", day_card=False)["id"] == "theme:fork"


def test_a_real_theme_row_is_found_by_its_id():
    step = cc.practice_step([KING_FIX, FORK_REAL], "missed_tactic")
    assert step == {"kind": "row", "id": "theme:fork", "label": "Practise it: Fork",
                    "href": "/training/theme/theme-fork?count=6&from=today"}
    assert cc.practice_step([KING_FIX, FORK_REAL], "king_safety")["id"] == "fix:find:G-S11-03:23"
    # with only the id to go on, too
    bare = {k: v for k, v in FORK_REAL.items() if k != "topic"}
    assert cc.practice_step([bare], "missed_tactic")["id"] == "theme:fork"



# --- a coach always gives the next step; no count of his games (coordinator 12-17)

class _NoWritesDB:
    """With no topic, nothing is read or written."""
    def __init__(self):
        self.writes = []

    def __getattr__(self, name):
        raise AssertionError(f"touched the database: {name}")

    def __getitem__(self, name):
        raise AssertionError(f"touched the database: {name}")


@pytest.mark.parametrize("status,label,href", [
    ("not_started", "Show me how I think", "/diagnostic"),
    ("in_progress", "Show me how I think", "/diagnostic"),
    ("complete", "Play a game with me", "/play-with-coach"),
    ("superseded", "Play a game with me", "/play-with-coach"),
    (None, "Play a game with me", "/play-with-coach"),
])
def test_no_weakness_yet_still_gets_a_step(status, label, href):
    async def go():
        async def diag():
            return status
        db = _NoWritesDB()
        step = await cc.after_home_answer(
            db, "u1", {"topic": None, "text": "I haven't settled on one thing for you yet."},
            question="What should I work on?", diagnostic_status=diag)
        return step, db
    step, db = asyncio.run(go())
    assert step == {"kind": "start", "id": None, "label": label, "href": href}
    assert db.writes == []                      # no topic: coach memory keeps nothing


def test_a_question_that_needs_no_step_gets_none():
    async def go():
        return await cc.after_home_answer(
            _NoWritesDB(), "u1", {"topic": None, "text": "A fork attacks two pieces at once."},
            question="What is a fork?", diagnostic_status=None)
    assert asyncio.run(go()) is None


@pytest.mark.parametrize("text,bad", [
    ("I haven't settled on one thing yet. I've only looked at one of your games.", True),
    ("I don't know what to recommend from the one game I've looked at.", True),
    ("I've read one of your games, and I haven't settled on one thing.", True),
    ("I've gone through 3 games of yours so far.", True),
    ("I've only seen a little of your chess so far.", False),
    ("In one of your games, with White, your queen on c6 could be taken.", False),
])
def test_a_count_of_his_games_is_refused(text, bad):
    assert bool(cc.games_seen_violations(text)) is bad, text


def test_the_no_pick_answers_count_no_games():
    """The no-model answers and the briefing for a student with nothing picked."""
    import re as _re
    from services.coaching_conversation import StudentContext
    for read in (None, {"games_read": 1}, {"games_read": 7}):
        student = StudentContext(game_read=read)
        for q in ("What should I work on?", "Why do I keep losing?", "Am I getting better?"):
            who = cc.for_this_question(student, q)
            text = cc.plain_answer(student=who, subject=cc.Subject("none"), facts=None,
                                   read=None, question=q)
            assert not cc.games_seen_violations(text), text
            assert not _re.search(r"\d", text), text
            assert not _re.search(r"\b(?:one|two|three|seven) (?:of your )?games?\b", text, _re.I), text
        assert "OF HIS GAMES AND HAVE" not in cc.student_briefing(cc.for_this_question(
            student, "What should I work on?"))


def test_the_weakness_named_is_the_one_the_answer_may_be_about():
    assert cc.named_weakness("You leave a piece where it can be taken.", SAFETY) == "piece_safety"
    assert cc.named_weakness("Good morning. Let us look at your openings.", SAFETY) is None
    assert cc.named_weakness("You leave pieces hanging.", StudentContext()) is None


def test_the_practice_step_is_todays_row_for_that_weakness():
    # The lead objective's row first, then the FIX row, then any row on it.
    assert cc.practice_step([FIX, LEAD, FORK_NEW], "piece_safety") == {
        "kind": "row", "id": "theme:hanging_piece", "label": "Practise it: Hanging pieces", "href": "/lessons/x"}
    assert cc.practice_step([FORK_NEW, FIX], "piece_safety")["id"] == "fix:find:g1:20"
    assert cc.practice_step([FORK_NEW], "missed_tactic")["id"] == "theme:fork"          # fork is a tactic
    # A row already done is not offered again.
    done = {**FIX, "done_at": datetime(2026, 12, 17, tzinfo=timezone.utc)}
    assert cc.practice_step([done], "piece_safety") == {
        "kind": "plan", "id": None, "label": "See today's plan", "href": "/home#today"}
    # No weakness named: no step.
    assert cc.practice_step([FIX], None) is None


@pytest.mark.asyncio
async def test_a_home_answer_is_kept_in_coach_memory_with_its_step():
    db = _DB()
    today = dp.local_day(datetime.now(timezone.utc), dp.zone("Asia/Kolkata")).isoformat()
    db[dp.COLLECTION].docs.append({"user_id": UID, "day": today, "tasks": [FORK_NEW, FIX]})
    step = await cc.after_home_answer(db, UID, {"topic": "piece_safety", "text": "x"}, tz_name="Asia/Kolkata")
    assert step["id"] == "fix:find:g1:20" and step["href"] == FIX["url"]
    [doc] = [d for d in db.coaching_topics.docs if d["topic_key"] == cr.counted_topic("piece_safety")]
    kinds = [(e["type"], e["surface"]) for e in doc["events"]]
    assert ("responded", cc.HOME_SURFACE) in kinds and ("practice_assigned", cc.HOME_SURFACE) in kinds
    assigned = next(e for e in doc["events"] if e["type"] == "practice_assigned")
    assert assigned["ref"] == {"kind": "daily_task", "id": "fix:find:g1:20"}
    # The student's own words are not kept (Mohit: only the reading).
    assert all("said" not in e and "question" not in e for e in doc["events"])


@pytest.mark.asyncio
async def test_no_weakness_named_writes_nothing_and_never_raises():
    db = _DB()
    assert await cc.after_home_answer(db, UID, {"topic": None, "text": "x"}) is None
    assert db.coaching_topics.docs == []
    assert await cc.after_home_answer(None, UID, {"topic": "piece_safety"}) is None


def test_the_limit_never_says_play_a_few_moves_with_no_game():
    assert "Play a few moves" in cc.limit_words(in_a_game=True)
    words = cc.limit_words(in_a_game=False)
    assert "move" not in words.lower() and not any(c.isdigit() for c in words)


def test_home_mounts_the_box_in_both_branches():
    src = (Path(__file__).resolve().parents[2] / "frontend/src/pages/HomePageNew.jsx").read_text(encoding="utf-8")
    split = src.index("{user?.coach_pages ? (")
    coach_branch = src[split:src.index(") : (", split)]
    other_branch = src[src.index(") : (", split):]
    assert "<AskYourCoach" in coach_branch and "<AskYourCoach" in other_branch
    assert 'id="today"' in coach_branch                       # "See today's plan" scrolls there
