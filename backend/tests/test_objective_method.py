"""The same objective, taught another way after the student's explanation.

Mohit, 17 Dec: "Keeping the same goal does not mean keeping the same
training activity. For example, if S11 explains that they didn't see an
opponent's threat, rather than calculating it incorrectly, the coach may need
to change its teaching method while retaining the same objective."
"""
from datetime import date, timedelta

import pytest

from services import coaching_objective as co
from services import coaching_relationship as cr
from services import daily_plan as dp
from services import objective_reading as orr
from tests.test_coaching_relationship_read import T0, UID
from tests.test_objective_reading import _games, _miss
from tests.test_objectives_lead import ITEMS, TODAY, _topics, _write
from tests.test_objectives_picker import _DB

LEAD = "lesson:steps:threats"
DAY = date(2026, 12, 17)


async def _lead(db, when=T0):
    lead, _ = co.choose_lead(TODAY, await _topics(db), when)
    return lead


async def _explain(db, answer, *, topic=LEAD, game="G-1", ply=61, said="", when=T0 + timedelta(hours=1)):
    return await orr.read_explanation(db, UID, topic, game, ply, answer=answer, said=said, now=when)


@pytest.mark.parametrize("answer,want", [("saw", "miscalculated"), ("considered", "miscalculated"),
                                         ("missed", "did_not_see"), ("missed_threat", "did_not_see"),
                                         ("plan", None)])
def test_the_talks_answers_name_how_it_went_wrong(answer, want):
    assert orr.explanation_code(answer, None) == want


def test_every_did_not_see_answer_the_talk_offers_is_read_as_not_seeing():
    """S11's move talk on d4 offers "I did not see their queen was attacking
    my rook" (missed_threat); a copy of the list read only "missed"."""
    from services.home_two_student import DID_NOT_SEE_IDS
    assert DID_NOT_SEE_IDS and all(orr.explanation_code(i, "") == "did_not_see" for i in DID_NOT_SEE_IDS)


@pytest.mark.asyncio
async def test_s11_i_did_not_see_their_threat_gives_the_probe():
    from tests.test_objective_reading import _file, _set_file
    db = _DB()
    _set_file(db, _file([]))
    await cr.record(db, UID, "missed_tactic", "discussed", "home", now=T0)
    out = await _explain(db, "missed_threat", topic="missed_tactic")
    assert out["method_changed"] == [{"topic_key": "missed_tactic", "method": "did_not_see", "on": "lead"}]
    lead = (await co.objectives(db, UID, now=T0 + timedelta(hours=1)))["lead"]
    assert lead["topic_key"] == "missed_tactic" and lead["activity"]["develop"] == "probe"


def test_typed_i_saw_it_is_not_read_as_a_miscalculation():
    # Only the tapped answers: "I saw the check" is a claim about a check.
    assert orr.explanation_code(None, "I saw the check") is None


@pytest.mark.asyncio
async def test_two_explanations_give_two_activities_and_the_same_lead():
    db = _DB()
    await _write(db, LEAD, "repair", "seen", title="Answer the threat to your king first", lead=True)
    before = await _lead(db)
    assert before["topic_key"] == LEAD and before["activity"]["kind"] == "lesson"

    out = await _explain(db, "missed")                                # "I did not see it"
    assert out["method_changed"] == [{"topic_key": LEAD, "method": "did_not_see"}]
    seen = await _lead(db)
    assert seen["topic_key"] == LEAD and seen["status"] == "seen" and seen["kind"] == "does_not_notice"
    assert _no_time(seen["activity"]) == {"slot": "develop", "kind": "develop", "develop": "probe", "method": "did_not_see"}
    task = dp.objective_task(seen, 1500, today=DAY)
    assert task["url"] == dp.DEVELOP_KINDS["probe"]["url"] and task["objective"] == LEAD
    assert co.METHOD_REASONS["did_not_see"] in task["text"]

    out = await _explain(db, "considered", when=T0 + timedelta(hours=2))   # saw it, chose another move
    assert out["kind_changed"] == [{"topic_key": LEAD, "from": "does_not_notice", "to": "does_not_apply"}]
    calc = await _lead(db)
    assert calc["topic_key"] == LEAD and calc["status"] == "seen" and calc["kind"] == "does_not_apply"
    assert calc["activity"]["develop"] == "calculation"
    task = dp.objective_task(calc, 1500, today=DAY)
    assert task["url"] == dp.DEVELOP_KINDS["calculation"]["url"]
    assert co.METHOD_REASONS["miscalculated"] in task["text"]
    # Said again: nothing new.
    assert (await _explain(db, "saw", when=T0 + timedelta(hours=3)))["method_changed"] == []


@pytest.mark.asyncio
async def test_the_clock_has_no_built_practice_so_the_step_stays_and_says_why():
    db = _DB()
    _games(db, ["G-2"], colour="black")
    _miss(db, "G-2", 19, "missed_tactic", colour="black")
    db.move_observations.docs[-1].update(time_left_seconds=12)        # his clock backs him
    await _write(db, LEAD, "repair", "seen", title="Answer the threat to your king first", lead=True,
                 evidence=[{"kind": "game_move", "id": "G-2:m19b"}])
    before = dp.objective_task(await _lead(db), 1500, today=DAY)
    out = await _explain(db, "time", game="G-2", ply=37, said="I saw it but I had 10 seconds left.")
    assert out["clock_record"] == "backs" and out["method_changed"] == [{"topic_key": LEAD, "method": "clock"}]
    lead = await _lead(db)
    # The kind moved (does_not_apply), and yet the activity is not calculation.
    assert lead["topic_key"] == LEAD and lead["kind"] == "does_not_apply"
    assert _no_time(lead["activity"]) == {"slot": "fix", "kind": "lesson", "idea": "steps:threats", "method": "clock"}
    after = dp.objective_task(lead, 1500, today=DAY)
    assert {k: after[k] for k in ("id", "slot", "url")} == {k: before[k] for k in ("id", "slot", "url")}
    assert co.METHOD_REASONS["clock"] in after["text"] and co.METHOD_REASONS["clock"] not in before["text"]


@pytest.mark.asyncio
async def test_an_explanation_never_makes_a_not_built_objective_lead():
    db = _DB()
    await _write(db, "need:endgame_clock", "repair", "seen", kind="does_not_apply", lead=True)
    out = await _explain(db, "missed", topic="need:endgame_clock")
    assert out["method_changed"] == [{"topic_key": "need:endgame_clock", "method": "did_not_see"}]
    obj = next(co.objective_of(d) for d in await _topics(db) if d["topic_key"] == "need:endgame_clock")
    assert obj["method"]["why"] == "did_not_see" and co.activity_of(obj) is None
    assert await _lead(db) == TODAY


@pytest.mark.asyncio
async def test_a_suspected_does_not_know_keeps_its_kind_and_its_checking_items():
    db = _DB()
    await _write(db, "lesson:investigate:rook_endings", "learn", "suspected", kind="does_not_know",
                 investigate=ITEMS, lead=True)
    out = await _explain(db, "considered", topic="lesson:investigate:rook_endings")
    assert out["kind_changed"] == []
    lead = await _lead(db)
    assert lead["kind"] == "does_not_know" and lead["activity"]["kind"] == "checking_items"


@pytest.mark.asyncio
async def test_a_rewrite_of_the_words_keeps_what_he_said():
    db = _DB()
    await _write(db, LEAD, "repair", "seen", title="Answer the threat to your king first", lead=True)
    await _explain(db, "missed")
    obj = await _write(db, LEAD, "repair", "seen", title="See their threat first", lead=True)
    assert obj["method"]["why"] == "did_not_see"


def test_a_step_done_today_stays_and_only_unstarted_ones_are_picked_again():
    """The live re-pick (daily_plan.merge_tasks): the lead's lesson step, done
    today, keeps its slot; the new method's step takes the Develop slot."""
    file = {"rating": 1500, "plan": {"steps": []}, "last_game": {}}
    lesson = {"chosen_from": "coach_lead", "topic_key": LEAD, "title": "Answer the threat",
              "activity": {"slot": "fix", "kind": "lesson", "idea": "steps:threats"}}
    probe = {**lesson, "activity": {"slot": "develop", "kind": "develop", "develop": "probe",
                                    "method": "did_not_see"}}
    stored = dp.build_tasks(file, {}, [], DAY, lead_task=dp.objective_task(lesson, 1500, today=DAY))
    fresh = dp.build_tasks(file, {}, [], DAY, lead_task=dp.objective_task(probe, 1500, today=DAY))
    lesson_id = next(t["id"] for t in stored if t.get("lead"))
    done = dp.merge_tasks(stored, fresh, {lesson_id}, None)
    assert next(t for t in done if t["slot"] == "fix")["id"] == lesson_id
    assert next(t for t in done if t["slot"] == "develop")["develop"] == "probe"
    untouched = dp.merge_tasks(stored, fresh, set(), None)
    assert lesson_id not in [t["id"] for t in untouched]
    assert next(t for t in untouched if t["slot"] == "develop")["develop"] == "probe"


# ------------------------------------------ S11's shape: the lead comes from focus
@pytest.mark.asyncio
async def test_s11_a_focus_lead_with_no_objective_changes_method_and_keeps_the_lead():
    """The loop check's S11: the lead "Spotting what you can win" comes from
    focus, with no stored objective. "I didn't see their threat" gives the
    probe; "I saw it but worked it out wrong" gives calculation; the lead
    is the same both times, and no objective is written."""
    from tests.test_objective_reading import _file, _set_file
    db = _DB()
    _set_file(db, _file([]))
    today = await co.active_objective(db, UID)
    assert today["topic_key"] == "missed_tactic" and today["chosen_from"] != "coach_lead"
    assert dp.objective_task((await co.objectives(db, UID, now=T0))["lead"], 1500, today=DAY) is None
    # The talk records on the topic before it reads the explanation.
    await cr.record(db, UID, "missed_tactic", "discussed", "home", now=T0)

    out = await _explain(db, "missed", topic="missed_tactic")
    assert out["method_changed"] == [{"topic_key": "missed_tactic", "method": "did_not_see", "on": "lead"}]
    lead = (await co.objectives(db, UID, now=T0 + timedelta(hours=1)))["lead"]
    assert lead["topic_key"] == "missed_tactic" and lead["chosen_from"] == today["chosen_from"]
    assert _no_time(lead["activity"]) == {"slot": "develop", "kind": "develop", "develop": "probe", "method": "did_not_see"}
    task = dp.objective_task(lead, 1500, today=DAY)
    assert task["slot"] == "develop" and task["url"] == dp.DEVELOP_KINDS["probe"]["url"]
    assert co.METHOD_REASONS["did_not_see"] in task["text"] and "spotting what you can win" in task["text"]

    out = await _explain(db, "saw", topic="missed_tactic", when=T0 + timedelta(hours=2))
    assert out["method_changed"] == [{"topic_key": "missed_tactic", "method": "miscalculated", "on": "lead"}]
    lead = (await co.objectives(db, UID, now=T0 + timedelta(hours=3)))["lead"]
    assert lead["topic_key"] == "missed_tactic" and lead["activity"]["develop"] == "calculation"
    assert co.METHOD_REASONS["miscalculated"] in dp.objective_task(lead, 1500, today=DAY)["text"]
    assert all(co.objective_of(d) is None for d in await _topics(db))


@pytest.mark.asyncio
async def test_an_explanation_on_another_topic_leaves_the_focus_lead_alone():
    from tests.test_objective_reading import _file, _set_file
    db = _DB()
    _set_file(db, _file([]))
    await cr.record(db, UID, "piece_safety", "discussed", "home", now=T0)
    out = await _explain(db, "missed", topic="piece_safety")
    assert out["method_changed"] == []
    lead = (await co.objectives(db, UID, now=T0 + timedelta(hours=1)))["lead"]
    assert "activity" not in lead and dp.objective_task(lead, 1500, today=DAY) is None


@pytest.mark.asyncio
async def test_the_clock_on_a_focus_lead_changes_no_step():
    from tests.test_objective_reading import _file, _set_file
    db = _DB()
    _set_file(db, _file([]))
    _games(db, ["G-2"], colour="black")
    _miss(db, "G-2", 19, "missed_tactic", colour="black")
    db.move_observations.docs[-1].update(time_left_seconds=12)
    await cr.record(db, UID, "missed_tactic", "discussed", "home", now=T0)
    await _explain(db, "time", topic="missed_tactic", game="G-2", ply=37, said="I saw it but I had 10 seconds left.")
    lead = (await co.objectives(db, UID, now=T0 + timedelta(hours=1)))["lead"]
    assert "activity" not in lead and dp.objective_task(lead, 1500, today=DAY) is None


# Every code Home 2 and the move talk can send as `answer` (the tapped
# choice ids in home_two_student, and the codes said_on_board reads from
# typed words), and what it does to the teaching method (loop check F11).
def _no_time(activity):
    """The activity without when he said it: that time is checked on its own
    (said_at, the 9G-R148 Develop-again rule)."""
    assert activity.get("said_at"), activity
    return {k: v for k, v in activity.items() if k != "said_at"}


TAP_TABLE = {
    # did not see it -> probe
    "missed": "did_not_see", "missed_threat": "did_not_see",
    # saw it, judged it wrong -> calculation
    "saw": "miscalculated", "considered": "miscalculated", "saw_misjudged": "miscalculated",
    # the clock -> the step stays (when the clock record backs him)
    "clock_low": "clock", "clock_fast": "clock", "time": "clock",
    # no change
    "clock_long": None, "plan": None, "unsure": None, "unread": None,
    "aim_attack": None, "aim_check": None, "aim_check_not": None, "aim_defend": None, "aim_develop": None,
    "aim_escape": None, "aim_fork": None, "aim_fork_not": None, "aim_mate": None, "aim_mate_not": None,
    "aim_move": None, "aim_move_not": None, "aim_take": None,
}


@pytest.mark.parametrize("code,want", sorted(TAP_TABLE.items()))
def test_every_tap_code_maps_to_a_method_or_no_change(code, want):
    assert orr.explanation_code(code, "") == want


def test_the_table_covers_every_choice_the_talk_offers():
    """A new choice id in home_two_student must be put in the table."""
    import re
    from pathlib import Path
    src = Path(__file__).resolve().parents[1].joinpath("services", "home_two_student.py").read_text(encoding="utf-8")
    offered = set(re.findall(r'"id": "([a-z_]+)"', src)) - {"go", "play", "whole"}   # buttons, not answers
    assert offered <= set(TAP_TABLE), sorted(offered - set(TAP_TABLE))
