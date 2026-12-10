"""The Progress page: what the coach knows, and what is changing.

services/progress_student.py. Guards the four ways this page could lie:
calling luck an improvement, calling finished practice an improvement, hiding
a student's real progress behind an empty state, and naming a different
objective from Home and Learn.
"""
import asyncio
import random
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services import progress_student as ps  # noqa: E402

START = datetime(2026, 11, 1, tzinfo=timezone.utc)
SAFETY = {"topic_key": "piece_safety", "what_to_do": "ask whether they can take it", "since": START}


def games(n, missed, chances=10):
    return [{"game_id": f"g{i}", "chances": chances, "missed": missed, "first_miss": 12}
            for i in range(n)]


def noisy(n, rate, seed, chances=20):
    rng = random.Random(seed)
    return [{"game_id": f"g{i}", "chances": chances,
             "missed": sum(rng.random() < rate for _ in range(chances))} for i in range(n)]


# -- change ----------------------------------------------------------------
def test_few_games_is_never_a_verdict_however_clean_they_are():
    assert ps.verdict_on_change(games(100, 3), games(19, 0)) == "not_enough"


def test_a_short_history_is_never_a_verdict_either():
    assert ps.verdict_on_change(games(19, 3), games(100, 0)) == "not_enough"


def test_a_real_fall_is_seen():
    assert ps.verdict_on_change(noisy(120, 0.20, 1), noisy(60, 0.05, 2)) == "steadier"


def test_a_real_rise_is_seen():
    assert ps.verdict_on_change(noisy(120, 0.05, 1), noisy(60, 0.20, 2)) == "slipping"


def test_luck_is_rarely_called_a_change():
    """Nothing changed in any of these 400 students. At a two-sided 5% about
    20 look changed; a rule that leaked much more would be telling students
    noise is progress."""
    said = [ps.verdict_on_change(noisy(120, 0.08, s), noisy(30, 0.08, s + 10_000))
            for s in range(400)]
    assert sum(v in ("steadier", "slipping") for v in said) <= 34


def test_about_the_same_needs_games_that_could_have_shown_it():
    rare = ps.verdict_on_change(noisy(40, 0.01, 1), noisy(22, 0.01, 2))
    assert rare == "not_enough"
    common = ps.verdict_on_change(noisy(120, 0.30, 3), noisy(100, 0.30, 4))
    assert common == "no_clear_change"


def change(since=30, counts=None, topic="piece_safety", before=100):
    objective = {**SAFETY, "topic_key": topic}
    own = {"since": [{"game_id": f"g{i}"} for i in range(since)], "before": []}
    if counts is None:
        counts = {"since": games(since, 1), "before": games(before, 1)}
    return ps.change_section(objective, own, True, counts)


def test_no_new_games_is_said_plainly():
    out = change(since=0)
    assert out["status"] == "no_games_since"
    assert "1 November" in out["detail"]


def test_a_handful_of_games_still_says_what_was_counted():
    """No floor stands in front of the count (Mohit, 2026-12-10). What the
    coach may NOT do off seven games is claim a direction, and it doesn't."""
    out = change(since=7)
    assert out["status"] == "counted"
    assert out["headline"] == "This is what I have seen so far."
    assert out["detail"].startswith("I will keep watching it in what you play after 1 November.")
    assert out["fact"] == (
        "In 7 games since 1 November, you put a piece where it could be taken 70 times. It was fine 63 times, and 7 times "
        "it would have cost you.")
    assert out["game"]["href"] == "/game/g0?move=12"


def test_games_that_prove_nothing_still_leave_the_coach_something_to_say():
    out = change(since=30, counts={"since": noisy(30, 0.01, 1), "before": noisy(60, 0.01, 2)})
    assert out["status"] == "counted"
    assert out["headline"] == "This is what I have seen so far."
    assert "stays the thing we work on" in out["detail"]


@pytest.mark.parametrize("topic", ["king_safety", "opponent_threats", "missed_tactic", "fork", "time_management"])
def test_ungraded_counts_never_become_a_verdict(topic):
    """docs/progress_page_scope.md 4b: nobody has graded these on our own
    players' games, so a fall from always to never is still only a count."""
    out = change(since=80, topic=topic,
                 counts={"since": games(80, 0), "before": games(120, 10)})
    assert out["status"] == "counted"
    assert "still watching" in out["detail"] or "keep watching" in out["detail"]


def test_a_topic_we_cannot_count_says_that():
    own = {"since": [{"game_id": "g"}], "before": []}
    out = ps.change_section({**SAFETY, "topic_key": "opening_knowledge"}, own, True, None)
    assert out["status"] == "not_measured"


def test_a_failed_read_is_not_reported_as_no_games():
    assert ps.change_section(SAFETY, None, True, None)["status"] == "unavailable"
    own = {"since": [{"game_id": "g"}], "before": []}
    assert ps.change_section(SAFETY, own, False, None)["status"] == "unavailable"


# -- the four rows ----------------------------------------------------------
DONE = {"studied": 3, "tried": 40, "found_with_help": 10, "found_alone": 20}


def test_finished_practice_never_fills_the_games_row():
    rows = {r["key"]: r for r in ps.steps_section(DONE, change(since=3))}
    assert rows["studied"]["state"] == rows["with_help"]["state"] == rows["alone"]["state"] == "done"
    assert rows["in_games"]["state"] == "unknown"
    assert rows["in_games"]["text"] == "I have seen it come up, and I am still watching it."


def test_only_a_measured_fall_fills_the_games_row():
    for status in ps._IN_GAMES:
        row = ps.steps_section(DONE, {"status": status})[-1]
        assert (row["state"] == "shown") == (status == "steadier")


def test_a_found_position_with_unknown_help_is_not_called_alone():
    class Rows:
        def __init__(self, rows): self.rows = rows
        def find(self, *_a, **_k): return self
        async def to_list(self, _n): return self.rows

    class DB:
        training_solve_attempts = Rows([{"solved": True}, {"solved": True, "assistance": "hint_shown"},
                                        {"solved": True, "assistance": "none"}, {"solved": False}])
        learning_sessions = Rows([{"events": [{"attempt": {"correct": True, "assistance": ["hint"]}}]}])
        plan_activity = Rows([{"step_key": "habit:gap:piece_safety:destination_safety_exact"},
                              {"step_key": "habit:gap:king_safety:ignored_king_attack"}])

    out = asyncio.run(ps._practice(DB, "u", "piece_safety"))
    assert out == {"studied": 2, "tried": 5, "found_with_help": 3, "found_alone": 1}


def test_games_against_the_coach_are_not_his_own_games():
    assert ps._OWN_GAMES["platform"] == {"$ne": "coach"}


# -- empty states ------------------------------------------------------------
@pytest.mark.parametrize("counted,evidence,stage", [
    ({"imported": 0, "read": 0, "being_read": 0}, False, "no_games"),
    ({"imported": 9, "read": 0, "being_read": 4}, False, "reading"),
    ({"imported": 9, "read": 0, "being_read": 0}, False, "waiting"),
    ({"imported": 9, "read": 1, "being_read": 0}, False, "read"),
    # Real progress is never hidden by a games count.
    ({"imported": 0, "read": 0, "being_read": 0}, True, "read"),
    (None, False, "unknown"),
    (None, True, "read"),
])
def test_stage(counted, evidence, stage):
    assert ps.stage_for(counted, evidence) == stage


def test_no_objective_is_not_blamed_on_a_student_with_many_games():
    few = ps.working_on_section(True, None, None, 2)
    many = ps.working_on_section(True, None, None, 118)
    assert "more analysed games" in few["message"]
    assert "not on you" in many["message"]
    assert ps.working_on_section(False, None, None, 118) == {"status": "unavailable"}


def test_the_objective_is_the_shared_one_word_for_word():
    out = ps.working_on_section(True, SAFETY, None, 30)
    assert out["what_to_do"] == SAFETY["what_to_do"]
    assert out["since"] == "1 November"
    assert out["why"] == "I picked this from your games."


def test_a_next_idea_is_not_a_weakness():
    """P3's focus bundle: teaching.kind "next_idea" is something new, so his mistakes are not counted under it."""
    idea = {**SAFETY, "title": "Rooks love open files", "teaching": {"kind": "next_idea", "principle": "x"}}
    counts = {"since": games(5, 1), "before": games(40, 1)}
    out = ps.working_on_section(True, idea, counts, 45)
    assert out["title"] == "Rooks love open files"
    assert out["why"] == "It's the next idea I'd like to show you."
    weakness = ps.working_on_section(True, {**idea, "teaching": {"kind": "weakness"}}, counts, 45)
    assert "it would have cost you" in weakness["why"]
    assert ps.working_on_section(True, SAFETY, counts, 45)["title"] == ps.title_for(SAFETY)


def test_a_next_idea_has_no_verdict_from_his_games(monkeypatch):
    from services import coaching_objective, journey_development, objective_practice

    idea = {**SAFETY, "title": "Rooks love open files", "teaching": {
        "kind": "next_idea", "principle": "Put a rook on it.", "lesson_status": "not_started"}}
    seen = {}

    async def objective(_db, _u): return dict(idea)
    async def strengths(_db, _u, limit=2): return []
    async def development(_db, _u, obj, *, change, why): seen.update(change=change, why=why)
    monkeypatch.setattr(coaching_objective, "active_objective", objective)
    monkeypatch.setattr(objective_practice, "recent_strengths", strengths)
    monkeypatch.setattr(journey_development, "development_for", development)
    base = asyncio.run(ps.read_base(_Broken(), "u"))
    assert base["change"] is None and seen == {"change": None, "why": "It's the next idea I'd like to show you."}
    assert journey_development._in_games(None, next_idea=True)["state"] == "unknown"
    assert journey_development._coach_next(idea, "piece_safety")["href"] == "/training/lesson"
    done = {**idea, "teaching": {**idea["teaching"], "lesson_status": "done"}}
    assert journey_development._coach_next(done, "piece_safety")["href"].startswith("/training/pattern/")


@pytest.mark.parametrize("topic, n, missed, said", [
    ("piece_safety", 1, 1, "you put a piece where it could be taken 10 times. It was fine 9 times, and once it would"),
    ("piece_safety", 3, 0, "you put a piece where it could be taken 30 times, and it was fine each time."),
    ("king_safety", 3, 1, "I saw them threaten something 30 times, and 3 got past you."),
    ("missed_tactic", 3, 1, "you walked past something you could have won in all of them."),
    ("fork", 1, 1, "you missed a fork."),
])
def test_how_often_it_went_wrong_comes_with_how_often_it_came_up(topic, n, missed, said):
    assert said in ps.count_sentence(topic, "Lately,", games(n, missed))


def test_why_comes_from_his_own_games():
    out = ps.working_on_section(True, SAFETY, {"since": games(5, 1), "before": games(40, 1)}, 45)
    assert out["why"] == (
        "In your last 20 games, you put a piece where it could be taken 200 times. It was fine 180 times, and 20 times it "
        "would have cost you.")


# -- strengths ---------------------------------------------------------------
def test_he_is_never_praised_for_the_thing_he_is_told_to_work_on():
    read = {"better_than_peers": [{"title": "Answering their threats"}, {"title": "Keeping pieces safe"}]}
    assert [s["text"] for s in ps.strengths_for("king_safety", [], read)] == [
        "You keep your pieces safe more often than most players around your level."]


def test_a_moment_links_to_the_move():
    out = ps.strengths_for(None, [{"text": "You found Nf3.", "source": {"game_id": "a", "move_number": 9}}], None)
    assert out == [{"kind": "moment", "text": "You found Nf3.", "href": "/game/a?move=9"}]


def test_other_habits_are_counts_and_carry_no_verdict():
    doc = {"progress": {
        "habits": [{"label": "Missing forks", "title": "Getting better",
                    "measured": {"now_games": 20, "now_hit_games": 3}}],
        "kept": [{"label": "Missing pins", "measured": {"now_games": 20, "now_hit_games": 0}}]}}
    assert ps.other_habits(doc) == [
        {"label": "Missing forks", "text": "In 3 of your last 20 games."},
        {"label": "Missing pins", "text": "Not in your last 20 games."}]
    assert ps.other_habits(None) == []


def test_the_thing_we_work_on_is_not_counted_twice_under_two_names():
    row = {"label": "Leaving a piece where it can be taken", "kind": "landing", "pattern": None,
           "measured": {"now_games": 20, "now_hit_games": 9}}
    doc = {"progress": {"habits": [row]}}
    assert ps.other_habits(doc, "piece_safety") == []
    assert len(ps.other_habits(doc, "king_safety")) == 1


# -- the whole thing ----------------------------------------------------------
class _Broken:
    def __getattr__(self, _name):
        raise RuntimeError("store down")

    def __getitem__(self, _name):
        raise RuntimeError("store down")


def test_one_dead_store_costs_only_its_own_section(monkeypatch):
    from services import coaching_objective, objective_practice

    async def objective(_db, _u): return dict(SAFETY)
    async def strengths(_db, _u, limit=2): return [{"text": "You found Nf3.", "source": {}}]
    monkeypatch.setattr(coaching_objective, "active_objective", objective)
    monkeypatch.setattr(objective_practice, "recent_strengths", strengths)

    out = asyncio.run(ps.build(_Broken(), "u"))
    assert out["stage"] == "read"
    assert out["working_on"]["what_to_do"] == SAFETY["what_to_do"]
    assert out["change"]["status"] == "unavailable"
    assert out["strengths"][0]["text"] == "You found Nf3."
    assert out["games"] is None


def test_no_engine_numbers_or_rating_words_reach_the_student():
    said = [str(change(since=n)) for n in (0, 7, 40)]
    said += [ps.count_sentence(t, "In your last 20 games,", games(20, m))
             for t in ("piece_safety", "king_safety", "missed_tactic", "fork", "time_management")
             for m in (0, 1)]
    for text in said:
        for word in ("centipawn", "cp", "%", "rating", "Elo", "eval"):
            assert word not in text.replace("recap", "")


def test_two_games_are_counted_and_not_turned_into_a_verdict():
    """The 30-chance floor that used to hide this count is gone (Mohit,
    2026-12-10: a coach forms an impression and revises it). What must not
    appear is a claim about direction off twelve chances."""
    out = change(since=2, counts={"since": games(2, 1, chances=6), "before": games(40, 1)})
    assert out["status"] == "counted"
    assert out["headline"] == "This is what I have seen so far."
    assert "12 times" in out["fact"]
    for claim in ("less often", "more often than before", "About the same"):
        assert claim not in out["headline"] and claim not in out["detail"]


def test_seven_games_holding_seventy_chances_keeps_its_count():
    out = change(since=7)
    assert out["status"] == "counted"
    assert "it was fine 63 times" in out["fact"].lower()
