"""Following what a student is learning, without overstating any of it.

services/journey_development.py. Guards the ways this section could lie:

* calling the picker being rerun a coaching history;
* counting a lesson the student never saw (a `rollout_mode: "shadow"` row
  written from a game observation) as a lesson he opened;
* calling a correct practice answer "on his own" when the record says the
  help state was never measured;
* carrying this objective's verdict onto an objective we are not following;
* reporting activity -- an opened task, a prepared Watch session -- as a
  learning outcome;
* saying "only the last one counts" in any of its wordings.
"""
import asyncio
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services import journey_development as jd  # noqa: E402

NOW = datetime(2026, 12, 10, tzinfo=timezone.utc)


def ago(days):
    return NOW - timedelta(days=days)


# --------------------------------------------------------------------------
# the smallest fake store that still honours the filters the code relies on
# --------------------------------------------------------------------------
def _matches(row, flt):
    for key, want in (flt or {}).items():
        got = row
        for part in key.split("."):
            got = (got or {}).get(part) if isinstance(got, dict) else None
        if isinstance(want, dict):
            for op, value in want.items():
                if op == "$ne" and got == value:
                    return False
                if op == "$in" and got not in value:
                    return False
                if op == "$nin" and got in value:
                    return False
                if op == "$gt" and not (got is not None and got > value):
                    return False
        elif got != want:
            return False
    return True


class Rows:
    def __init__(self, rows=()):
        self.rows = [dict(r) for r in rows]
        self._found = None

    def find(self, flt=None, _projection=None):
        self._found = [r for r in self.rows if _matches(r, flt)]
        return self

    def sort(self, field, direction=1):
        self._found = sorted(self._found, key=lambda r: (r.get(field) is None, r.get(field)),
                             reverse=direction < 0)
        return self

    async def to_list(self, _n=None):
        return list(self._found)


class DB:
    def __init__(self, **collections):
        self._c = {name: Rows(rows) for name, rows in collections.items()}

    def __getattr__(self, name):
        return self._c.setdefault(name, Rows())

    def __getitem__(self, name):
        return self._c.setdefault(name, Rows())


FOCUS_CHURN = [
    # The picker rerun five times in 50 minutes on one afternoon. One decision.
    {"user_id": "u", "type": "weakness", "status": "superseded_v6",
     "topic_key": "piece_safety", "started_at": ago(160)},
    {"user_id": "u", "type": "weakness", "status": "superseded_v7",
     "topic_key": "piece_safety", "started_at": ago(160)},
    {"user_id": "u", "type": "weakness", "status": "superseded_v8",
     "topic_key": "piece_safety", "started_at": ago(160)},
    {"user_id": "u", "type": "weakness", "status": "closed_detector_not_plannable",
     "topic_key": "piece_safety", "started_at": ago(159)},
]
FOCUS_REAL = [
    {"user_id": "u", "type": "weakness", "status": "escalated",
     "topic_key": "missed_tactic", "started_at": ago(54), "locked_until": ago(40)},
    {"user_id": "u", "type": "weakness", "status": "escalated",
     "topic_key": "king_safety", "started_at": ago(39), "locked_until": ago(25)},
    {"user_id": "u", "type": "weakness", "status": "active",
     "topic_key": "missed_tactic", "started_at": ago(9), "locked_until": ago(-5)},
]
TACTIC = {"topic_key": "missed_tactic", "what_to_do": "look for every capture you can make",
          "since": ago(9), "chosen_from": "focus"}
STEADIER = {"status": "steadier", "headline": "It is going wrong less often.",
            "fact": "3 of 40 lately, 20 of 120 before.", "game": {"href": "/game/g1?move=8"}}


def run(db, objective=TACTIC, **kw):
    return asyncio.run(jd.development_for(db, "u", objective, **kw))


def kinds(out, index=0):
    return {k["key"]: k for k in out["objectives"][index]["evidence"]}


def all_text(out):
    found = []

    def walk(node):
        if isinstance(node, dict):
            for key, value in node.items():
                if isinstance(value, str) and key in (
                        "text", "title", "state_text", "since_text", "revisited",
                        "why_chosen", "still_to_do", "label"):
                    found.append(value)
                else:
                    walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(out)
    return found


# -- the objective's history ------------------------------------------------
def test_the_picker_being_rerun_is_not_a_coaching_history():
    out = run(DB(user_active_focus=FOCUS_CHURN + FOCUS_REAL))
    keys = [o["key"] for o in out["objectives"]]
    assert keys.count("piece_safety") == 1       # not four afternoon entries
    assert keys[0] == "missed_tactic"             # the current one leads
    assert all(o["state"] in ("current", "resting", "earlier") for o in out["objectives"])


def test_coming_back_to_an_objective_is_said_as_coming_back():
    out = run(DB(user_active_focus=FOCUS_REAL))
    current = out["objectives"][0]
    assert current["state"] == "current"
    assert current["revisited"] and "first" in current["revisited"]
    # Both dates, so nobody reads one 14-day block as the whole story.
    assert "17 October" in current["revisited"] and "1 December" in current["revisited"]


def test_an_objective_set_aside_is_not_called_finished():
    out = run(DB(user_active_focus=FOCUS_REAL))
    king = next(o for o in out["objectives"] if o["key"] == "king_safety")
    assert king["state"] == "resting"
    assert "not finished" in king["since_text"]


def test_a_stopped_objective_says_why_without_blaming_the_student():
    out = run(DB(user_active_focus=FOCUS_CHURN + FOCUS_REAL))
    safety = next(o for o in out["objectives"] if o["key"] == "piece_safety")
    assert safety["state"] == "earlier"
    assert "could not see it clearly enough" in safety["since_text"]


def test_an_objective_from_the_coach_file_still_appears():
    """`chosen_from: "game_read"` has no focus document behind it."""
    out = run(DB(), objective={"topic_key": "piece_safety", "what_to_do": "ask who can take it",
                               "since": ago(3), "chosen_from": "game_read"})
    assert out["objectives"][0]["key"] == "piece_safety"
    assert out["objectives"][0]["state"] == "current"


# -- the four kinds of evidence --------------------------------------------
def test_a_lesson_the_student_never_saw_is_not_a_lesson_he_opened():
    shadow = {"user_id": "u", "rollout_mode": "shadow", "status": "shadow",
              "skill_id": "missed_tactic_missed_fork", "created_at": ago(5),
              "title": "Forks"}
    out = run(DB(user_active_focus=FOCUS_REAL, learning_sessions=[shadow]))
    assert kinds(out)["explored"]["state"] == "nothing_yet"
    assert kinds(out)["understood"]["state"] == "nothing_yet"


def test_opening_a_lesson_is_looking_at_it_and_never_understanding_it():
    opened = {"user_id": "u", "status": "active", "skill_id": "missed_tactic_missed_fork",
              "created_at": ago(4), "title": "Forks"}
    out = run(DB(user_active_focus=FOCUS_REAL, learning_sessions=[opened]))
    assert kinds(out)["explored"]["state"] == "shown"
    assert kinds(out)["understood"]["state"] == "nothing_yet"


def test_finishing_a_lesson_is_not_the_same_as_doing_it_in_a_game():
    done = {"user_id": "u", "status": "completed", "skill_id": "missed_tactic_missed_fork",
            "created_at": ago(4), "updated_at": ago(4), "title": "Forks"}
    out = run(DB(user_active_focus=FOCUS_REAL, learning_sessions=[done]),
              change={"status": "counted"})
    assert kinds(out)["understood"]["state"] == "shown"
    assert kinds(out)["in_games"]["state"] == "watching"
    assert kinds(out)["alone"]["state"] == "nothing_yet"


def test_plan_work_is_activity_and_lands_only_under_looking_at_it():
    plan = [{"user_id": "u", "action": "learn", "step_key": "habit:gap:missed_tactic:x",
             "ref": "learn", "at": ago(2)},
            {"user_id": "u", "action": "find", "step_key": "habit:gap:missed_tactic:x",
             "ref": "g7:14", "at": ago(1)}]
    out = run(DB(user_active_focus=FOCUS_REAL, plan_activity=plan))
    k = kinds(out)
    assert k["explored"]["state"] == "shown" and len(k["explored"]["steps"]) == 2
    assert k["understood"]["state"] == "nothing_yet"
    assert k["alone"]["state"] == "nothing_yet"
    assert any(s["href"] == "/game/g7?move=14" for s in k["explored"]["steps"])


def test_a_correct_answer_with_the_help_state_unmeasured_is_not_called_his_own():
    """Every production attempt carries `assistance: "not_measured"`."""
    attempt = {"user_id": "u", "puzzle_id": "p1", "correct": True, "at": ago(2),
               "admission": {"quality_id": "tactic:fork_with_stored_payoff"},
               "measurement": {"assistance": "not_measured", "first_answer": False,
                               "retry_index": 2}}
    out = run(DB(user_active_focus=FOCUS_REAL, puzzle_attempts=[attempt]))
    alone = kinds(out)["alone"]
    assert alone["state"] == "unknown"
    assert "could not see whether the answer was on screen" in alone["text"]


def test_a_first_time_answer_with_nothing_showing_is_his_own():
    attempt = {"user_id": "u", "puzzle_id": "p1", "correct": True, "at": ago(2),
               "admission": {"quality_id": "tactic:fork_with_stored_payoff"},
               "measurement": {"assistance": "not_measured", "first_answer": True,
                               "retry_index": 0}}
    out = run(DB(user_active_focus=FOCUS_REAL, puzzle_attempts=[attempt]))
    assert kinds(out)["alone"]["state"] == "shown"
    assert kinds(out)["with_help"]["state"] == "nothing_yet"


def test_the_same_answer_after_a_reveal_is_help_not_his_own():
    attempt = {"user_id": "u", "puzzle_id": "p1", "correct": True, "at": ago(2),
               "admission": {"quality_id": "tactic:fork_with_stored_payoff"},
               "measurement": {"first_answer": True, "retry_index": 0}}
    db = DB(user_active_focus=FOCUS_REAL, puzzle_attempts=[attempt],
            puzzle_reveals=[{"user_id": "u", "puzzle_id": "p1", "created_at": ago(3)}])
    out = run(db)
    assert kinds(out)["with_help"]["state"] == "shown"
    assert kinds(out)["alone"]["state"] == "nothing_yet"


def test_practice_for_another_objective_is_not_this_objective_s_evidence():
    attempt = {"user_id": "u", "puzzle_id": "p1", "correct": True, "at": ago(2),
               "admission": {"quality_id": "gap:piece_safety:destination_safety_exact"},
               "measurement": {"first_answer": True, "retry_index": 0}}
    out = run(DB(user_active_focus=FOCUS_CHURN + FOCUS_REAL, puzzle_attempts=[attempt]))
    assert kinds(out)["alone"]["state"] == "nothing_yet"
    safety = next(o for o in out["objectives"] if o["key"] == "piece_safety")
    assert {k["key"]: k["state"] for k in safety["evidence"]}["alone"] == "shown"


def test_a_cause_filed_under_another_vocabulary_is_not_claimed_for_this_objective():
    """`fundamental: "threat_awareness"` has no published mapping onto a focus
    topic, and inventing one would file it under whatever we happen to be
    teaching."""
    accepted = [{"user_id": "u", "answered_before_reveal": True, "game_id": "g9",
                 "created_at": ago(3), "fundamental": "threat_awareness"}]
    out = run(DB(user_active_focus=FOCUS_REAL, player_accepted_causes=accepted))
    assert kinds(out)["understood"]["state"] == "nothing_yet"
    # It is still part of the story, under the place it happened.
    review = next(s for s in out["surfaces"] if s["key"] == "review")
    assert review["state"] == "used" and "before I showed you" in review["text"]


# -- what the games are allowed to say -------------------------------------
def test_only_a_real_fall_in_his_own_games_reads_as_better():
    for status in jd._GAMES_SAID:
        out = run(DB(user_active_focus=FOCUS_REAL), change={"status": status})
        assert (kinds(out)["in_games"]["state"] == "shown") == (status == "steadier")


def test_the_verdict_never_carries_onto_an_objective_we_stopped_following():
    out = run(DB(user_active_focus=FOCUS_REAL), change=STEADIER)
    king = next(o for o in out["objectives"] if o["key"] == "king_safety")
    assert {k["key"]: k for k in king["evidence"]}["in_games"]["state"] == "unknown"
    assert kinds(out)["in_games"]["state"] == "shown"


def test_games_that_could_not_be_read_are_not_silence():
    out = run(DB(user_active_focus=FOCUS_REAL), change=None)
    assert kinds(out)["in_games"]["state"] == "unknown"


# -- every coaching experience, section 11 ---------------------------------
def test_watching_a_game_through_is_told_without_calling_it_learned():
    db = DB(user_active_focus=FOCUS_REAL,
            watch_sessions=[{"user_id": "u", "status": "ready", "created_at": ago(2),
                             "game_id": "g1", "stops": [{"ply": 30}, {"ply": 44}]}],
            watch_answers=[{"user_id": "u", "game_id": "g1", "ply": 30, "tier": "best",
                            "san": "Ng6", "at": ago(1)},
                           {"user_id": "u", "game_id": "g1", "ply": 44, "tier": "mistake",
                            "san": "Rf2", "at": ago(1)}])
    out = run(db)
    watch = next(s for s in out["surfaces"] if s["key"] == "watch")
    assert watch["state"] == "used"
    assert "had a go yourself at 2 moments" in watch["text"]
    assert "finding the move once" in watch["text"]
    assert "went through 1 game to the end" in watch["text"]
    # Watching is never evidence on the objective itself.
    assert all(k["state"] == "nothing_yet" for k in out["objectives"][0]["evidence"]
               if k["key"] in ("understood", "with_help", "alone"))
    assert any(r["kind"] == "watch" for r in out["timeline"])


def test_a_stop_answered_but_the_game_not_finished_is_not_called_finished():
    db = DB(user_active_focus=FOCUS_REAL,
            watch_sessions=[{"user_id": "u", "status": "ready", "created_at": ago(2),
                             "game_id": "g1", "stops": [{"ply": 30}, {"ply": 44}]}],
            watch_answers=[{"user_id": "u", "game_id": "g1", "ply": 30, "tier": "good",
                            "san": "Ng6", "at": ago(1)}])
    watch = next(s for s in run(db)["surfaces"] if s["key"] == "watch")
    assert "had a go yourself at 1 moment" in watch["text"]
    assert "to the end" not in watch["text"]


def test_another_students_answers_are_not_his():
    db = DB(user_active_focus=FOCUS_REAL,
            watch_sessions=[{"user_id": "u", "status": "ready", "created_at": ago(2),
                             "game_id": "g1", "stops": [{"ply": 30}]}],
            watch_answers=[{"user_id": "other", "game_id": "g1", "ply": 30,
                            "tier": "best", "at": ago(1)}])
    watch = next(s for s in run(db)["surfaces"] if s["key"] == "watch")
    assert watch["state"] == "nothing_yet"


def test_a_prepared_watch_session_is_not_a_watched_one():
    db = DB(user_active_focus=FOCUS_REAL,
            watch_sessions=[{"user_id": "u", "status": "ready", "created_at": ago(1),
                             "game_id": "g1"}])
    watch = next(s for s in run(db)["surfaces"] if s["key"] == "watch")
    assert watch["state"] == "nothing_yet"
    assert "not sat through one" in watch["text"]


def test_talking_it_over_comes_from_the_conversation_that_is_kept():
    db = DB(user_active_focus=FOCUS_REAL, reflection_sessions=[
        {"user_id": "u", "reflection_kind": "coaching_conversation", "game_id": "g4",
         "created_at": ago(2), "coaching": {"move_number": 41}}])
    chat = next(s for s in run(db)["surfaces"] if s["key"] == "chat")
    assert chat["state"] == "used" and chat["href"] == "/game/g4?move=41"


def test_an_assisted_game_with_the_coach_is_not_proof_on_his_own():
    db = DB(user_active_focus=FOCUS_REAL, coach_sessions=[
        {"user_id": "u", "game_mode": "coach", "evidence_mode": "practice_assisted",
         "status": "resigned", "created_at": ago(6)}])
    out = run(db)
    play = next(s for s in out["surfaces"] if s["key"] == "play")
    assert play["state"] == "used" and "not yet proof on your own" in play["text"]
    assert kinds(out)["alone"]["state"] == "nothing_yet"


def test_every_surface_is_named_even_before_anything_happens():
    out = run(DB(user_active_focus=FOCUS_REAL))
    keys = [s["key"] for s in out["surfaces"]]
    assert set(keys) >= {"review", "play", "practice", "learn", "chat"}
    assert all(s["state"] == "nothing_yet" for s in out["surfaces"])


def test_the_timeline_is_one_story_in_date_order():
    db = DB(user_active_focus=FOCUS_REAL,
            learning_sessions=[{"user_id": "u", "status": "completed", "title": "Forks",
                                "skill_id": "missed_tactic_missed_fork", "created_at": ago(4)}],
            puzzle_attempts=[{"user_id": "u", "puzzle_id": "p1", "correct": True, "at": ago(2),
                              "admission": {"quality_id": "tactic:fork_with_stored_payoff"},
                              "measurement": {"first_answer": True, "retry_index": 0}}],
            coach_sessions=[{"user_id": "u", "game_mode": "coach", "created_at": ago(6)}])
    rows = run(db)["timeline"]
    assert [r["kind"] for r in rows[:2]] == ["practice", "lesson"]
    assert {"objective", "play"} <= {r["kind"] for r in rows}
    assert len(rows) <= jd.TIMELINE_SHOWN


# -- the wording the brief removes ------------------------------------------
# The measurement-report voice, plus every phrase lane PAGE flagged on
# 10 December as breaking the brief's rule.
BANNED = ("only the last one counts", "counted", "measured", "sample",
          "centipawn", "cp loss", "opportunity rate", "detector", "shadow",
          "mastery", "mastered", "call it yet", "not calling", "my records",
          "verdict", "metric")


def test_the_measurement_report_voice_is_gone():
    db = DB(user_active_focus=FOCUS_REAL,
            learning_sessions=[{"user_id": "u", "status": "completed", "title": "Forks",
                                "skill_id": "missed_tactic_missed_fork", "created_at": ago(4)}],
            plan_activity=[{"user_id": "u", "action": "learn", "at": ago(2),
                            "step_key": "habit:gap:missed_tactic:x", "ref": "learn"}])
    for status in jd._GAMES_SAID:
        for line in all_text(run(db, change={"status": status})):
            low = line.lower()
            assert not any(word in low for word in BANNED), line


def test_nothing_claims_the_student_is_done_from_an_opened_lesson():
    db = DB(user_active_focus=FOCUS_REAL,
            learning_sessions=[{"user_id": "u", "status": "active", "title": "Forks",
                                "skill_id": "missed_tactic_missed_fork", "created_at": ago(4)}])
    out = run(db, change={"status": "counted"})
    left = out["objectives"][0]["still_to_do"]
    assert "no hint" in left and "no answer showing" in left


def test_a_student_with_nothing_at_all_gets_no_section():
    assert run(DB(), objective=None) is None


# -- what makes the coach write again ---------------------------------------
def test_the_evidence_key_moves_when_something_happened_and_not_otherwise():
    rows = [{"user_id": "u", "puzzle_id": "p1", "correct": True, "at": ago(5),
             "admission": {"quality_id": "tactic:fork_with_stored_payoff"},
             "measurement": {"first_answer": True, "retry_index": 0}}]
    first = run(DB(user_active_focus=FOCUS_REAL, puzzle_attempts=rows))["evidence_key"]
    again = run(DB(user_active_focus=FOCUS_REAL, puzzle_attempts=rows))["evidence_key"]
    assert first == again
    later = run(DB(user_active_focus=FOCUS_REAL, puzzle_attempts=rows + [
        {**rows[0], "puzzle_id": "p2", "at": ago(1)}]))["evidence_key"]
    assert later != first


def test_a_lesson_moves_the_key_so_the_note_is_not_only_about_games():
    base = DB(user_active_focus=FOCUS_REAL)
    with_lesson = DB(user_active_focus=FOCUS_REAL,
                     learning_sessions=[{"user_id": "u", "status": "completed",
                                         "skill_id": "missed_tactic_missed_fork",
                                         "title": "Forks", "created_at": ago(1),
                                         "updated_at": ago(1)}])
    assert run(base)["evidence_key"] != run(with_lesson)["evidence_key"]


# -- it never takes the page down ------------------------------------------
def test_a_store_that_fails_costs_its_own_rows_only():
    class Broken(Rows):
        def find(self, *_a, **_k):
            raise RuntimeError("store down")

    db = DB(user_active_focus=FOCUS_REAL)
    db._c["puzzle_attempts"] = Broken()
    out = run(db, change=STEADIER)
    assert out["objectives"][0]["key"] == "missed_tactic"
    assert kinds(out)["in_games"]["state"] == "shown"


@pytest.mark.parametrize("objective", [None, {}, {"topic_key": None}])
def test_no_objective_still_tells_the_story_so_far(objective):
    out = run(DB(user_active_focus=FOCUS_REAL), objective=objective)
    assert out is not None
    assert [o["state"] for o in out["objectives"]] and "current" not in [
        o["state"] for o in out["objectives"]]


# -- why this objective, and nothing dressed up as a reason -----------------
def test_the_reason_is_a_reason_and_not_the_instruction_repeated():
    out = run(DB(user_active_focus=FOCUS_REAL))
    current = out["objectives"][0]
    # With no focus score behind it there is no honest reason to give.
    assert current["why_chosen"] is None
    assert current["coach_next"]["text"] == TACTIC["what_to_do"]


def test_a_higher_scoring_topic_we_cannot_teach_is_not_written_out_of_the_reason():
    """`threat_awareness` outscored `missed_tactic` on 1 December and sat in
    `not_plannable`, so "worse than anything in your games" would be false."""
    rows = [dict(FOCUS_REAL[-1], picker_score=33.9,
                 not_plannable=[{"topic": "threat_awareness", "score": 35.4}])]
    why = run(DB(user_active_focus=rows))["objectives"][0]["why_chosen"]
    assert "both teach you and set" in why

    plain = [dict(FOCUS_REAL[-1], picker_score=33.9, not_plannable=[])]
    assert "anything else in your games" in run(
        DB(user_active_focus=plain))["objectives"][0]["why_chosen"]


def test_the_caller_s_own_sentence_from_the_games_wins():
    out = run(DB(user_active_focus=FOCUS_REAL), why="In your last 20 games it cost you 7 times.")
    assert out["objectives"][0]["why_chosen"].startswith("In your last 20 games")


def test_an_opening_is_never_shown_by_its_internal_name():
    db = DB(user_active_focus=FOCUS_REAL, user_opening_progress=[
        {"user_id": "u", "opening_name": "philidor_defense", "times_applied_in_games": 2,
         "times_practiced": 3, "introduced_at": ago(20)}])
    openings = next(s for s in run(db)["surfaces"] if s["key"] == "openings")
    assert "Philidor Defense" in openings["text"] and "philidor_defense" not in openings["text"]
    # Those moves happened in a game against the coach, so it cannot say "real game".
    assert "game with me" in openings["text"] and "real game" not in openings["text"]


def test_the_same_thing_twice_in_one_day_is_one_line_in_the_story():
    twice = [{"user_id": "u", "status": "active", "title": "Italian Game",
              "skill_id": "opening_italian_white", "created_at": ago(3)},
             {"user_id": "u", "status": "active", "title": "Italian Game",
              "skill_id": "opening_italian_white", "created_at": ago(3)}]
    rows = run(DB(user_active_focus=FOCUS_REAL, learning_sessions=twice))["timeline"]
    assert sum(1 for r in rows if "Italian Game" in r["text"]) == 1


def test_every_claim_that_rests_on_an_inference_can_be_tapped():
    db = DB(user_active_focus=FOCUS_REAL, puzzle_attempts=[
        {"user_id": "u", "puzzle_id": "p1", "correct": True, "at": ago(2),
         "admission": {"quality_id": "tactic:fork_with_stored_payoff"},
         "measurement": {"first_answer": True, "retry_index": 0}}])
    alone = kinds(run(db))["alone"]
    assert alone["state"] == "shown" and alone["how_known"]
    assert "never been put on screen" in alone["how_known"]
    assert "cannot see that either way" in alone["how_known"]
