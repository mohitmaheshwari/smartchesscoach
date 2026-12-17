"""The curriculum inside the daily plan: NEW and LOOK BACK on the day card,
and the demos §49, §52 and §54 on fixtures (chessguru_tasks/CURRICULUM/scope.md)."""
import asyncio
import re
from datetime import date, datetime, timedelta, timezone

from services import curriculum_map as cm
from services import daily_plan as dp
from services.curriculum_map import StudentState

TODAY = date(2026, 12, 14)
NOW = datetime(2026, 12, 14, 12, tzinfo=timezone.utc)


def at(days_ago):
    return NOW - timedelta(days=days_ago)


def fork_alone(days_ago):
    """Three right theme-drill answers. Since Step 6 the drill names the idea,
    so these are practice with help, never "alone"."""
    return [{"puzzle_id": f"lichess_puzzles:f{i}", "correct": True, "at": at(days_ago), "topic": "theme-fork"}
            for i in range(3)]


def found_alone(idea, days_ago, n=3, tag="a", correct=True):
    """A coach-memory topic with `n` "find the better move" answers asked
    for first (right alone): what can still make a tactic idea his own."""
    return {"user_id": "u1", "topic_key": f"lesson:theme:{idea}", "events": [
        {"type": "practised_with_help", "at": at(days_ago), "surface": "game_review_find",
         "answer": "right_alone" if correct else "wrong", "ref": {"kind": "solve_attempt", "id": f"g{tag}{i}_m1"}}
        for i in range(n)]}


# --------------------------------------------------------------------------
# A small read-only Mongo stand-in
# --------------------------------------------------------------------------
def _match(doc, query):
    for k, v in query.items():
        got = doc
        for part in k.split("."):
            got = got.get(part) if isinstance(got, dict) else None
        if isinstance(v, dict) and "$regex" in v:
            if not (isinstance(got, str) and re.search(v["$regex"], got)):
                return False
        elif isinstance(v, dict) and "$in" in v:
            if got not in v["$in"]:
                return False
        elif isinstance(v, dict) and ("$exists" in v or "$ne" in v):
            if "$exists" in v and (got is not None) != v["$exists"]:
                return False
            if "$ne" in v and got == v["$ne"]:
                return False
        elif got != v:
            return False
    return True


class _Cursor:
    def __init__(self, rows):
        self.rows = rows

    def sort(self, *a, **k):
        return self

    def limit(self, n):
        self.rows = self.rows[:n]
        return self

    async def to_list(self, n=None, length=None):
        return [dict(r) for r in self.rows]

    def __aiter__(self):
        self._it = iter(self.rows)
        return self

    async def __anext__(self):
        try:
            return dict(next(self._it))
        except StopIteration:
            raise StopAsyncIteration


class _Coll:
    def __init__(self, rows=()):
        self.rows = list(rows)

    def find(self, query=None, projection=None):
        return _Cursor([r for r in self.rows if _match(r, query or {})])

    async def find_one(self, query=None, projection=None, sort=None):
        rows = [r for r in self.rows if _match(r, query or {})]
        return dict(rows[0]) if rows else None


class _DB:
    def __init__(self, **cols):
        self.cols = cols

    def __getattr__(self, name):
        return self.cols.setdefault(name, _Coll())

    def __getitem__(self, name):
        return self.cols.setdefault(name, _Coll())


def run(coro):
    return asyncio.run(coro)


def day_plan(db, rating, history=(), rec=None, priority=(), game=None):
    return run(dp.curriculum(db, "u1", rating, list(history), TODAY, rec or {}, list(priority), game))


def file(rating):
    return {"rating": rating, "plan": {}, "traps": {}, "clock_advice": {}, "last_game": {}}


# --------------------------------------------------------------------------
# Evidence -> standings
# --------------------------------------------------------------------------
def test_study_game_answers_count_for_the_idea_the_game_teaches():
    db = _DB(puzzle_attempts=_Coll([{"user_id": "u1", "puzzle_id": "lichess_puzzles:s1", "correct": True,
                                     "at": at(1), "topic": "study-s1"}]),
             teaching_games=_Coll([{"puzzle_id": "s1", "idea": "pin"}]))
    st = run(cm.load_standings(db, "u1", {}))
    assert st["theme:pin"].state == StudentState.CAN_DO_WITH_HELP


def test_skill_tree_lessons_read_coach_memory_learned_lists():
    db = _DB(coach_memory=_Coll([{"user_id": "u1", "learning": {"endgames_learned": ["endgame_opposition"]}}]))
    st = run(cm.load_standings(db, "u1", {}))
    assert st["skill:endgame_opposition"].established


# --------------------------------------------------------------------------
# Demo §49: proactive education without new games
# --------------------------------------------------------------------------
def test_demo_49_a_student_with_no_games_gets_a_new_idea_and_an_honest_reason():
    db = _DB()
    plan, due = day_plan(db, 1000)
    assert plan["tactic"]["id"] == "theme:mate_in_one"
    assert plan["tactic"]["reason_code"] == "level"
    assert due == {}
    tasks = dp.build_tasks(file(1000), {}, [], TODAY, plan=plan, due=due)
    new = next(t for t in tasks if t["slot"] == "new")
    # No game read and no diagnostic: nothing says he needs a habit, so no
    # habit class, at any rating (Mohit, 15 Dec). The ladder's idea.
    assert plan["basics"] is None
    assert new["id"] == "theme:mate_in_one"
    task = dp.curriculum_theme_task(plan["tactic"], 1000)
    # Since lessons-6c, mate_in_one is taught by the checks-first lesson while
    # the student still has an unanswered position in it (daily_plan
    # LESSON_FOR_IDEA + checks_first_lesson.card_ready). So the card opens the
    # lesson and keeps the theme drill as drill_url. The honest reason is the
    # same either way.
    assert task["topic"] == "lesson:checks_first"
    assert task["action"] == "lesson" and task["url"] == "/lessons/checks-first"
    assert task["drill_url"].startswith("/training/theme/theme-mate_in_one")
    assert task["text"].startswith("A good next idea at your level.")
    # His games show he leaves pieces where they are lost (6 of 20, at or
    # above Mohit's 25% bar): that habit's class.
    plan, _ = day_plan(_DB(**_evidence(loose=(6, 14))), 1000)
    new = dp.pick_new(1000, {}, set(), list(dp.NEW_KINDS), None, (), plan)
    assert plan["basics"]["id"] == "steps:loose_pieces"
    assert new["id"] == "steps:loose_pieces" and new["url"] == "/learn-the-moves?class=loose_pieces"
    assert "mistake" not in new["text"].lower() and "your level" not in new["text"]


# --------------------------------------------------------------------------
# Demo §54: progression to advanced knowledge
# --------------------------------------------------------------------------
def test_demo_54_free_pieces_established_brings_fork_with_no_new_mistake():
    plan, _ = day_plan(_DB(coaching_topics=_Coll([found_alone("hanging_piece", 5)])), 1300)
    pick = plan["tactic"]
    assert pick["reason_code"] == "next_step"
    assert "theme:hanging_piece" in cm.curriculum_map()[pick["id"]].after
    assert "free pieces" in pick["reason_text"]


def test_three_right_theme_drill_answers_do_not_make_free_pieces_his_own():
    """Step 6: the drill page is headed with the theme, so three right
    answers there are practice with help: no "You solve it on your own now"."""
    rows = [{"user_id": "u1", "puzzle_id": f"lichess_puzzles:h{i}", "correct": True, "at": at(5),
             "topic": "theme-hanging_piece"} for i in range(3)]
    plan, _ = day_plan(_DB(puzzle_attempts=_Coll(rows)), 1300)
    st = cm.build_standings(cm.curriculum_map(), rows, {}, {}, {})
    assert st["theme:hanging_piece"].state == StudentState.CAN_DO_WITH_HELP
    assert plan["tactic"]["reason_code"] != "next_step"


def test_six_wrong_answers_keep_the_same_idea_instead_of_moving_on():
    rows = [{"user_id": "u1", "puzzle_id": f"lichess_puzzles:w{i}", "correct": False, "at": at(1),
             "topic": "theme-mate_in_one"} for i in range(6)]
    plan, _ = day_plan(_DB(puzzle_attempts=_Coll(rows)), 1000)
    assert (plan["tactic"]["id"], plan["tactic"]["reason_code"]) == ("theme:mate_in_one", "continue")


# --------------------------------------------------------------------------
# Demo §52: learning retention
# --------------------------------------------------------------------------
def _look(days, rows):
    db = _DB(puzzle_attempts=_Coll([{"user_id": "u1", **r} for r in rows]))
    _, due = day_plan(db, 1300, history=days)
    return dp.pick_look_back(days, TODAY, due), db


def test_demo_52_day_three_brings_fork_back_as_one_unseen_position():
    look, _ = _look([], fork_alone(4))
    assert look["of"] == "theme:fork" and look["count"] == 1 and look["topic"] == "theme-fork"
    assert "not seen" in look["text"]


def test_demo_52_solved_alone_later_makes_it_reliable_and_nothing_is_due():
    doc = found_alone("fork", 4)
    doc["events"] += found_alone("fork", 0, n=1, tag="new")["events"]
    st = cm.build_standings(cm.curriculum_map(), [], {}, {}, {}, memory_topics=[doc])
    assert st["theme:fork"].state == StudentState.RELIABLE
    # A right theme-drill answer later is not recall: the page named the idea.
    drill = cm.build_standings(cm.curriculum_map(), [{"puzzle_id": "lichess_puzzles:new", "correct": True,
                                                       "at": at(0), "topic": "theme-fork"}], {}, {}, {},
                               memory_topics=[found_alone("fork", 4)])
    assert drill["theme:fork"].state == StudentState.CAN_DO_ALONE
    history = [{"day": TODAY.isoformat(), "tasks": [{"slot": "look_back", "of": "theme:fork", "done_at": NOW}]}]
    assert cm.due_look_back(cm.curriculum_map(), st, dp.look_back_days(history), TODAY + timedelta(days=1)) is None


def test_demo_52_right_only_after_the_answer_was_shown_is_not_recall():
    doc = found_alone("fork", 4)
    # Wrong on a new position, then right on the same one once the review showed it.
    doc["events"] += found_alone("fork", 0, n=1, tag="new", correct=False)["events"]
    doc["events"] += [{**found_alone("fork", 0, n=1, tag="new")["events"][0], "answer": "right_with_help"}]
    st = cm.build_standings(cm.curriculum_map(), [], {}, {}, {}, memory_topics=[doc])
    assert st["theme:fork"].state == StudentState.CAN_DO_ALONE and st["theme:fork"].needs_reinforcement
    due = cm.due_look_back(cm.curriculum_map(), st, {}, TODAY + timedelta(days=1))
    assert due["reason_code"] == "slipped"
    task = dp.curriculum_look_back(due, TODAY + timedelta(days=1))
    assert "slipped" in task["text"]


def test_a_finished_theme_task_is_not_learning_so_no_look_back():
    """Six wrong attempts ticked the old day task. The old rule would bring it
    back as 'learned'; the curriculum does not."""
    history = [{"day": (TODAY - timedelta(days=4)).isoformat(), "tasks": [
        {"slot": "new", "kind": "theme", "id": "theme:fork", "title": "Fork", "topic": "theme-fork", "done_at": at(4)}]}]
    rows = [{"puzzle_id": f"lichess_puzzles:w{i}", "correct": False, "at": at(4), "topic": "theme-fork"} for i in range(6)]
    assert dp.pick_look_back(history, TODAY) is not None          # the old rule
    look, _ = _look(history, rows)
    assert look is None


# --------------------------------------------------------------------------
# The day card keeps working when the curriculum cannot be read
# --------------------------------------------------------------------------
def test_no_curriculum_falls_back_to_the_old_ladder():
    tasks = dp.build_tasks(file(1250), {}, [], TODAY)
    assert next(t for t in tasks if t["slot"] == "new")["id"] == "theme:back_rank_mate"


def test_a_broken_read_returns_none_not_an_error():
    class Broken:
        def __getattr__(self, name):
            raise RuntimeError("down")

    assert day_plan(Broken(), 1200) == (None, None)


def test_knowledge_day_skips_a_lesson_already_opened():
    plan, _ = day_plan(_DB(), 1200)
    first = plan["knowledge"]["id"]
    opened = [{"day": (TODAY - timedelta(days=1)).isoformat(), "tasks": [
        {"slot": "new", "kind": "lesson", "id": f"lesson:{first.split(':', 1)[1]}", "done_at": at(1)}]}]
    plan2, _ = day_plan(_DB(), 1200, history=opened)
    assert plan2["knowledge"]["id"] != first


def test_daily_theme_drill_skips_every_puzzle_he_tried_right_or_wrong():
    from services import motif_drill_service as md

    db = _DB(puzzle_attempts=_Coll([
        {"user_id": "u1", "puzzle_id": "lichess_puzzles:a", "correct": False},
        {"user_id": "u1", "puzzle_id": "lichess_puzzles:b", "correct": True},
        {"user_id": "u2", "puzzle_id": "lichess_puzzles:c", "correct": False}]))
    assert run(md._attempted_ids(db, "u1")) == {"lichess_puzzles:a", "lichess_puzzles:b"}
    assert run(md._solved_ids(db, "u1")) == {"lichess_puzzles:b"}


def test_look_back_names_a_weekday_only_inside_the_last_week():
    due = {"id": "theme:fork", "title": "Fork", "reason_code": "recall", "first_practised": at(10)}
    assert "more than a week ago" in dp.curriculum_look_back(due, TODAY)["text"]
    due["first_practised"] = at(3)
    assert "on Friday" in dp.curriculum_look_back(due, TODAY)["text"]


# --------------------------------------------------------------------------
# Learning steps written to coach memory
# --------------------------------------------------------------------------
def test_learning_steps_for_each_kind_of_answer():
    """Coordinator 14 Dec: shown_independently only on the fresh right answer
    that makes the idea his own (the 3rd); earlier right answers are practice."""
    first = [{"puzzle_id": "a", "correct": False, "at": at(9)}]
    assert cm.learning_steps([], "a", True, at(9)) == ["introduced", "practised_with_help"]
    assert cm.learning_steps([], "a", False, at(9)) == ["introduced", "practised_with_help"]
    assert cm.learning_steps(first, "a", True, at(9)) == ["practised_with_help"]      # answer was shown
    two = [{"puzzle_id": f"p{i}", "correct": True, "at": at(11)} for i in range(2)]
    assert cm.learning_steps(two, "p2", True, at(10)) == ["shown_independently"]      # the 3rd fresh right
    assert cm.learning_steps(two, "p0", True, at(10)) == ["practised_with_help"]      # a repeat, not fresh
    alone = [{"puzzle_id": f"p{i}", "correct": True, "at": at(10)} for i in range(3)]
    assert cm.learning_steps(alone, "new", True, at(5)) == ["recalled"]               # 5 days after alone
    assert cm.learning_steps(alone, "new", True, at(9)) == ["practised_with_help"]    # too soon to be recall
    assert cm.learning_steps(alone, "new", False, at(5)) == ["practised_with_help"]


def test_look_back_due_date_is_one_rule_for_day_card_and_coach_memory():
    alone = cm.standing_from_attempts([{"puzzle_id": f"p{i}", "correct": True, "at": at(5)} for i in range(3)])
    first_day = at(5).date()
    assert cm.look_back_due_date(alone, ()) == first_day + timedelta(days=3)
    assert cm.look_back_due_date(alone, [first_day + timedelta(days=3)]) == first_day + timedelta(days=10)
    assert cm.look_back_due_date(alone, [first_day + timedelta(days=3), first_day + timedelta(days=10)]) is None
    slipped = cm.standing_from_attempts([{"puzzle_id": f"p{i}", "correct": True, "at": at(9)} for i in range(3)]
                                        + [{"puzzle_id": "n", "correct": False, "at": at(2)}])
    assert cm.look_back_due_date(slipped, ()) == at(2).date() + timedelta(days=1)
    assert cm.look_back_due_date(cm.standing_from_attempts([], {"state": "knows"}), ()) is None
    assert cm.look_back_due_date(cm.IdeaStanding(), ()) is None


def test_lesson_look_back_due_reads_the_same_stores_as_the_day_card():
    rows = [{"user_id": "u1", "puzzle_id": f"lichess_puzzles:f{i}", "correct": True, "at": at(5),
             "topic": "theme-fork"} for i in range(3)]
    db = _DB(puzzle_attempts=_Coll(rows))
    assert run(cm.lesson_look_back_due(db, "u1", "lesson:theme:fork")) == at(5).date() + timedelta(days=3)
    assert run(cm.lesson_look_back_due(db, "u1", "lesson:theme:pin")) is None
    assert run(cm.lesson_look_back_due(db, "u1", "piece_safety")) is None


def test_record_learning_step_writes_to_coach_memory_with_the_attempt_as_proof(monkeypatch):
    from services import coaching_relationship as cr

    calls = []

    async def fake_record_once(db, user_id, topic_key, event_type, surface, *, ref=None, now=None, **kw):
        calls.append((user_id, topic_key, event_type, surface, ref, kw.get("answer")))
        return {"type": event_type}

    monkeypatch.setattr(cr, "record_once", fake_record_once)
    db = _DB(puzzle_attempts=_Coll([
        {"_id": "x1", "user_id": "u1", "puzzle_id": "lichess_puzzles:a", "correct": True, "at": at(0),
         "topic": "theme-fork"}]))
    steps = run(cm.record_learning_step(db, "u1", "theme-fork", "lichess_puzzles:a", True, "x1", now=at(0)))
    assert steps == ["introduced", "practised_with_help"]          # one right answer is not yet his own
    # The puzzle is the item; the answer's code rides along: right, with the
    # theme named on the page (Step 6).
    assert calls[0] == ("u1", "lesson:theme:fork", "introduced", "curriculum",
                        {"kind": "puzzle", "id": "lichess_puzzles:a"}, "right_with_help")
    assert all(cr.valid_topic(c[1]) and c[2] in cr.CLIENT_EVENTS for c in calls)


def test_a_topic_outside_the_curriculum_writes_nothing_and_never_raises(monkeypatch):
    from services import coaching_relationship as cr

    monkeypatch.setattr(cr, "record_once", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("x")))
    assert run(cm.record_learning_step(_DB(), "u1", "piece_safety", "lichess_puzzles:a", True, "x1")) == []
    assert run(cm.record_learning_step(_DB(), "u1", "theme-fork", "lichess_puzzles:a", True, "x1")) == []


def test_study_page_answers_had_a_hint_so_they_are_help_not_independence():
    assert cm.learning_steps([], "s1", True, at(0), assisted=True) == ["introduced", "practised_with_help"]
    rows = [{"puzzle_id": f"lichess_puzzles:s{i}", "correct": True, "at": at(1), "topic": f"study-s{i}"} for i in range(4)]
    st = cm.build_standings(cm.curriculum_map(), rows, {f"s{i}": "fork" for i in range(4)}, {}, {})
    assert st["theme:fork"].state == StudentState.CAN_DO_WITH_HELP and st["theme:fork"].first_correct == 0


def test_skill_lesson_pages_send_introduced_then_practice_with_help(monkeypatch):
    from services import coaching_relationship as cr

    calls = []

    async def fake_record(db, user_id, topic_key, event_type, surface, **kw):
        calls.append((topic_key, event_type, kw.get("ref")))
        return {"type": event_type}

    monkeypatch.setattr(cr, "record", fake_record)
    assert cm.skill_steps("seen", True) == ["introduced"]
    assert cm.skill_steps("seen", False) == []
    assert cm.skill_steps("correct", False) == ["practised_with_help"]          # a guided lesson
    steps = run(cm.record_skill_step(_DB(), "u1", "endgame_opposition", "correct", True, "opposition"))
    assert steps == ["introduced", "practised_with_help"]
    assert calls[0] == ("lesson:skill:endgame_opposition", "introduced", {"kind": "lesson", "id": "opposition"})
    assert all(cr.valid_topic(t) and e in cr.CLIENT_EVENTS for t, e, _ in calls)
    assert run(cm.record_skill_step(_DB(), "u1", "not_a_skill", "seen", True)) == []


def test_lesson_look_backs_due_reads_the_day_doc_or_works_it_out():
    from services.daily_plan import local_day, zone

    today = local_day(datetime.now(timezone.utc), zone(None))
    db = _DB(daily_plans=_Coll([{"user_id": "u1", "day": today.isoformat(), "look_backs_due": ["lesson:theme:fork"]}]))
    assert run(cm.lesson_look_backs_due(db, "u1")) == {"lesson:theme:fork"}
    # No day made yet: worked out from the same stores (fork alone 5 days ago -> due on day 3).
    five_ago = datetime.now(timezone.utc) - timedelta(days=5)
    rows = [{"user_id": "u1", "puzzle_id": f"lichess_puzzles:f{i}", "correct": True, "at": five_ago,
             "topic": "theme-fork"} for i in range(3)]
    assert run(cm.lesson_look_backs_due(_DB(puzzle_attempts=_Coll(rows)), "u1")) == {"lesson:theme:fork"}
    assert run(cm.lesson_look_backs_due(_DB(), "u1")) == set()


def test_the_day_doc_keeps_every_due_lesson_topic():
    rows = [{"user_id": "u1", "puzzle_id": f"lichess_puzzles:f{i}", "correct": True, "at": at(4), "topic": "theme-fork"}
            for i in range(3)]
    plan, _ = day_plan(_DB(puzzle_attempts=_Coll(rows)), 1300)
    assert plan["look_backs_due"] == ["lesson:theme:fork"]


def test_away_twelve_days_day_three_stays_owed_and_day_ten_keeps_its_gap():
    """Coordinator 14 Dec: an idea done alone, then 12 days away."""
    d0 = at(12)
    alone = cm.standing_from_attempts([{"puzzle_id": f"p{i}", "correct": True, "at": d0} for i in range(3)])
    back = TODAY
    # The missed day 3 is still owed, and is today's look back.
    st = {"theme:fork": alone}
    due = cm.due_look_back(cm.curriculum_map(), st, {}, back)
    assert due["id"] == "theme:fork" and due["reason_code"] == "recall"
    # Done today: the next one keeps the 7-day gap instead of coming tomorrow.
    assert cm.look_back_due_date(alone, [back]) == back + timedelta(days=7)
    assert cm.due_look_back(cm.curriculum_map(), st, {"theme:fork": [back]}, back + timedelta(days=1)) is None
    assert cm.due_look_back(cm.curriculum_map(), st, {"theme:fork": [back]}, back + timedelta(days=7))["id"] == "theme:fork"
    # And the words do not name a weekday from two weeks ago.
    assert "more than a week ago" in dp.curriculum_look_back(due, back)["text"]


def test_away_twelve_days_new_still_moves_on_but_says_level_after_two_weeks():
    m = cm.curriculum_map()
    st = {"theme:hanging_piece": cm.standing_from_attempts(
        [{"puzzle_id": f"h{i}", "correct": True, "at": at(12)} for i in range(3)])}
    assert cm.next_new(m, st, 1300, now=NOW)["reason_code"] == "next_step"            # within 14 days
    st_old = {"theme:hanging_piece": cm.standing_from_attempts(
        [{"puzzle_id": f"h{i}", "correct": True, "at": at(20)} for i in range(3)])}
    pick = cm.next_new(m, st_old, 1300, now=NOW)
    assert pick["reason_code"] in ("level", "opening", "in_games")                     # no stale "just learned"
    # Its prerequisites: free pieces, or First Steps classes a rated player is presumed to know.
    assert all(p == "theme:hanging_piece" or p.startswith("steps:") for p in m[pick["id"]].after)


def _stuck_on_skewer():
    rows = [{"user_id": "u1", "puzzle_id": f"lichess_puzzles:{c}", "correct": ok, "at": at(d), "topic": "theme-skewer"}
            for c, ok, d in (("a", False, 3), ("b", False, 2), ("c", True, 1))]
    # Pin, the step before, done alone (found first in his own games).
    return _DB(puzzle_attempts=_Coll(rows), coaching_topics=_Coll([found_alone("pin", 20)]))


def test_stuck_with_a_game_for_that_idea_gets_the_real_game():
    game = {"puzzle_id": "g1", "idea": {"key": "skewer", "title": "Skewer"}, "opening": "Italian Game"}
    plan, due = day_plan(_stuck_on_skewer(), 1300, game=game)
    assert plan["tactic"]["reason_code"] == "another_way"
    new = dp.pick_new(1300, {}, set(), ["theme", "game", "trap", "lesson"], game, (), plan)
    assert new["kind"] == "game" and new["url"].startswith("/study/g1")
    assert new["text"].startswith("This one has been hard. Let's try it another way, in a real game.")


def test_stuck_without_a_game_never_promises_one():
    plan, _ = day_plan(_stuck_on_skewer(), 1300)
    new = dp.pick_new(1300, {}, set(), ["theme", "game", "trap", "lesson"], None, (), plan)
    assert new["kind"] == "theme" and "real game" not in new["text"]
    assert new["text"].startswith(dp.ANOTHER_WAY_NO_GAME)


# --------------------------------------------------------------------------
# First Steps on the day card (coordinator, 14 Dec)
# --------------------------------------------------------------------------
def _users(level):
    return _Coll([{"user_id": "u1", "self_assessed_level": level}])


def _evidence(captures=(0, 0), loose=(0, 0), threats=(0, 0), games=3):
    """{games, move_observations} for u1: his own recent games, and per
    habit (missed, handled) chances on his moves (curriculum_map.habit_chances)."""
    gs = [{"user_id": "u1", "game_id": f"e{i}", "is_analyzed": True, "platform": "lichess",
           "user_color": "white", "played_at_utc": at(i + 1)} for i in range(games)]
    rows, n = [], 0

    def add(**fact):
        nonlocal n
        rows.append({"user_id": "u1", "game_id": f"e{n % max(games, 1)}", "ply": n, "color": "white", **fact})
        n += 1

    for _ in range(captures[0]):
        add(tactic_opportunity={"free_material": {"eligible": True, "fires": True}},
            execution_quality="mistake", cp_loss=200)
    for _ in range(captures[1]):
        add(tactic_opportunity={"free_material": {"eligible": True, "fires": False}})
    for _ in range(loose[0]):
        add(destination_safety_exact={"eligible": True, "outcome": "miss"})
    for _ in range(loose[1]):
        add(destination_safety_exact={"eligible": True, "outcome": "handled"})
    for _ in range(threats[0]):
        add(ignored_opponent_threat=True)
    for _ in range(threats[1]):
        add(responded_to_threat=True)
    return {"games": _Coll(gs), "move_observations": _Coll(rows)}


def test_a_new_student_with_no_games_gets_the_rook_class():
    plan, _ = day_plan(_DB(users=_users("learning_moves")), None)
    new = dp.pick_new(None, {}, set(), list(dp.NEW_KINDS), None, (), plan)
    assert new["id"] == "steps:rook" and new["action"] == "class"
    assert new["url"] == "/learn-the-moves?class=rook" and new["title"] == "How the rook moves"
    assert new["text"] == "The rook goes in straight lines until something is in the way."


def test_an_objective_alone_is_not_evidence_for_a_habit_class(monkeypatch):
    """chessguru.ai/learn-the-moves?class=captures on the Home of a player
    above the habits' ceiling (15 Dec): his objective folded into a habit,
    and a habit in focus skipped the ceiling. The ladder's idea now."""
    import services.coaching_objective as co

    for topic in ("piece_safety", "missed_tactic", "king_safety", "opening_knowledge"):
        async def objective(db, uid, topic=topic):
            return {"topic_key": topic}
        monkeypatch.setattr(co, "active_objective", objective)
        plan, due = day_plan(_DB(), 1300)
        new = dp.pick_new(1300, {}, set(), list(dp.NEW_KINDS), None, (), plan)
        assert plan["basics"] is None and not str(new["id"]).startswith("steps:")
        assert "learn-the-moves" not in str(new.get("url"))
    # A habit class he once passed is not practised or looked back at either.
    plan, due = day_plan(_DB(academy_class_sessions=_captures_passed(3)), 1300)
    assert plan["basics"] is None and due == {} and plan["look_backs_due"] == []
    # With his games showing loose pieces, that habit leads.
    async def safety(db, uid):
        return {"topic_key": "piece_safety"}
    monkeypatch.setattr(co, "active_objective", safety)
    passed = _Coll([{"user_id": "u1", "self_serve": True, "kind": "class", "class_id": c, "passed": True,
                     "started_at": at(9) - timedelta(minutes=9), "finished_at": at(9), "item_state": {},
                     "practised": True} for c in ("captures", "threats")])
    plan, _ = day_plan(_DB(academy_class_sessions=passed), 1100)
    assert plan["basics"] is None                     # the objective alone: no class
    plan, _ = day_plan(_DB(academy_class_sessions=passed, **_evidence(loose=(6, 14))), 1300)
    assert plan["basics"]["id"] == "steps:loose_pieces"


def test_a_class_task_ticks_on_a_finished_session_and_its_look_back_on_a_recall():
    task = dict(dp.curriculum_basics_task({"id": "steps:captures", "reason_text": ""}))
    look = dict(dp.basics_look_back({"id": "steps:captures", "reason_code": "recall", "first_practised": at(3)}, TODAY))
    assert look["url"] == "/learn-the-moves?class=captures&recall=1" and "not seen" not in look["text"]
    # A look back done today ticks the look back, not the class.
    assert dp.apply_proofs([task, look], {}, {}, {}, NOW, {("captures", "recall"): 1})
    assert look["done_at"] == NOW and "done_at" not in task
    assert dp.apply_proofs([task], {}, {}, {}, NOW, {("captures", "class"): 1}) and task["done_at"] == NOW


def _checkmate_passed():
    return _Coll([{"user_id": "u1", "self_serve": True, "kind": "class", "class_id": "checkmate", "passed": True,
                   "started_at": at(2) - timedelta(minutes=9), "finished_at": at(2), "item_state": {}}])


def _day(db, rating=None):
    plan, due = day_plan(db, rating)
    return plan, dp.build_tasks(file(rating), {}, [], TODAY, plan=plan, due=due)


def test_while_learning_the_rules_there_is_no_game_on_the_card():
    plan, tasks = _day(_DB(users=_users("learning_moves")))
    assert plan["stage"] == "rules"
    assert [t["slot"] for t in tasks] == ["new"] and tasks[0]["id"] == "steps:rook"
    doc = {"day": TODAY.isoformat(), "tasks": tasks, "stage": plan["stage"]}
    assert dp.payload(doc, [], TODAY)["stage"] == "rules"


def test_rules_passed_makes_the_first_game_the_days_step_until_one_is_played():
    plan, tasks = _day(_DB(users=_users("learning_moves"), academy_class_sessions=_checkmate_passed()))
    assert plan["stage"] == "first_game"
    play = next(t for t in tasks if t["slot"] == "play")
    assert play["title"] == "Play your first game." and play["url"] == "/play-with-coach"
    assert next(t for t in tasks if t["slot"] == "new")["id"] == "steps:captures"
    played = _Coll([{"user_id": "u1", "ended_at": at(1)}])
    plan, tasks = _day(_DB(users=_users("learning_moves"), academy_class_sessions=_checkmate_passed(),
                           coach_sessions=played))
    assert plan["stage"] is None
    assert next(t for t in tasks if t["slot"] == "play")["title"] == "Play a game against your coach."


def test_a_rated_beginner_keeps_the_game_on_the_card():
    plan, tasks = _day(_DB(users=_users("know_rules")), 600)
    assert plan["stage"] is None and any(t["slot"] == "play" for t in tasks)


# --------------------------------------------------------------------------
# Practice on real games, the day after a habit class (coordinator, 14 Dec)
# --------------------------------------------------------------------------
def _captures_passed(days_ago=1):
    return _Coll([{"user_id": "u1", "self_serve": True, "kind": "class", "class_id": "captures", "passed": True,
                   "started_at": at(days_ago) - timedelta(minutes=9), "finished_at": at(days_ago),
                   "item_state": {}}])


def test_the_day_after_captures_new_is_three_real_positions_then_the_next_class():
    from services import habit_positions as hp

    # The beginner path he chose ("I'm new"): its habits come in order, as before.
    plan, tasks = _day(_DB(users=_users("learning_moves"), academy_class_sessions=_captures_passed()), 600)
    new = next(t for t in tasks if t["slot"] == "new")
    assert new["id"] == "practice:steps:captures" and new["practice"] is True
    assert new["text"] == "You passed it yesterday. Three positions from real games, near your level."
    items = new["url"].split("&items=")[1].split(",")
    assert len(items) == hp.PRACTICE_COUNT == len(set(items))
    assert all(hp.belongs("captures", i) for i in items)
    # Near his level: 600 -> rated 400 to 700.
    rated = {f"real-win_free-{r[0]}": r[1] for r in hp.pools()["win_free"]}
    assert all(400 <= rated[i] <= 700 for i in items)
    # Offered yesterday and skipped: the next class, never held up.
    offered = [{"day": "2026-12-13", "tasks": [dict(new, done_at=None)]}]
    plan, _ = day_plan(_DB(users=_users("learning_moves"), academy_class_sessions=_captures_passed(2)),
                       600, offered)
    assert plan["basics"]["id"] == "steps:threats" and not plan["basics"].get("practice")


# --------------------------------------------------------------------------
# One level for a student with no rated game (journey proof, 14 Dec)
# --------------------------------------------------------------------------
def test_level_is_his_rating_else_what_he_told_us_else_1200():
    assert dp.level_of(950, "know_rules") == 950
    assert dp.level_of(None, "know_rules") == 800
    assert dp.level_of(None, None) == 1200 and dp.level_of(None, "nonsense") == 1200


def test_the_drill_a_card_opens_is_at_the_cards_level_with_no_rated_game():
    """The day card taught a self-rated 800 at 800; the drill it opened fell
    back to 1200 and served 1050-1450 puzzles."""
    from services import motif_drill_service as mds

    said = _Coll([{"user_id": "u1", "self_assessed_level": "know_rules"}])
    assert run(mds._rating_for(_DB(users=said), "u1")) == 800
    filed = _DB(users=said, player_coach_files=_Coll([{"user_id": "u1", "rating": 950}]))
    assert run(mds._rating_for(filed, "u1")) == 950
    # A rated game still decides first, as before.
    rated = _DB(users=said, games=_Coll([{"user_id": "u1", "user_rating": 1310}]))
    assert run(mds._rating_for(rated, "u1")) == 1310


def test_the_cards_theme_supply_uses_the_same_level(monkeypatch):
    seen = []
    monkeypatch.setattr(dp, "supply_in_window", lambda theme, low, high: seen.append((low, high)) or 10_000)
    # This test is about the DRILL's level, so it needs the drill path. Since
    # lessons-6c a student with an unanswered checks-first position gets the
    # lesson instead, and the drill's supply is never asked for. A student who
    # has answered them all is the one this test means.
    from services import checks_first_lesson as cf

    async def answered_them_all(db, user_id):
        return False

    monkeypatch.setattr(cf, "card_ready", answered_them_all)
    db = _DB(users=_Coll([{"user_id": "u1", "self_assessed_level": "know_rules"}]))
    plan, due = run(dp.curriculum(db, "u1", None, [], TODAY, {}, []))
    assert plan["level"] == 800
    dp.build_tasks(file(None), {}, [], TODAY, plan={**plan, "basics": None}, due=due)
    from services.topic_practice_themes import rating_window
    assert seen and seen[0] == rating_window(800)
