"""Step 9C phase 1b and 2: objectives reach the picker as its own inputs.

A seen Repair or Learn objective on a map idea joins `missed`. ONE idea gets
`focus` with its title: seen Repair, else seen Learn, else suspected Learn
(phase 2, "the variant", signed 17 Dec). Anything else gives the picker
nothing, and no objective gives exactly the old inputs.
"""
from datetime import timedelta

import pytest

from services import coaching_objective as co
from services import curriculum_map as cm
from services import daily_plan as dp
from tests.test_coaching_relationship_read import T0, UID, _Coll, _Cursor
from tests.test_coaching_relationship_read import _DB as _SharedDB


class _ExistsColl(_Coll):
    """The shared fake, plus {"field": {"$exists": True}} on a find."""
    def find(self, query, projection=None):
        exists = {k for k, v in query.items() if isinstance(v, dict) and "$exists" in v}
        rest = {k: v for k, v in query.items() if k not in exists}
        return _Cursor([d for d in super().find(rest).docs if all(d.get(k) is not None for k in exists)])


class _DB(_SharedDB):
    def __getitem__(self, name):
        return self.setdefault(name, _ExistsColl())

IDEAS = {"theme:fork": object(), "theme:defensive_move": object(), "skill:endgame_rule_of_square": object()}


async def _write(db, topic, strand, status, kind="does_not_know", title="T", **kw):
    if status == "seen":
        kw.setdefault("evidence", [{"kind": "game_move", "id": "g1:30"}])
    return await co.write_objective(db, UID, topic, strand=strand, status=status, kind=kind,
                                    words={"title": title}, proposed_by="coach_pass", now=T0, **kw)


@pytest.mark.asyncio
async def test_no_objective_gives_the_old_inputs():
    assert await dp.objective_picks(_DB(), UID, IDEAS) == ([], frozenset(), None)


@pytest.mark.asyncio
async def test_seen_repair_and_seen_learn_join_missed():
    db = _DB()
    await _write(db, "lesson:theme:defensive_move", "repair", "seen", kind="does_not_notice", title="Answer the threat")
    await _write(db, "lesson:skill:endgame_rule_of_square", "learn", "seen")
    assert await dp.objective_picks(db, UID, IDEAS) == (
        ["theme:defensive_move", "skill:endgame_rule_of_square"], frozenset({"theme:defensive_move"}),
        "Answer the threat")


@pytest.mark.asyncio
async def test_a_seen_learn_objective_takes_focus_over_a_suspected_one():
    """Only one Learn objective is held per strand, seen before suspected;
    a seen one takes focus, so the suspected one gives nothing."""
    db = _DB()
    await _write(db, "lesson:theme:fork", "learn", "suspected", title="Spotting a fork")
    await _write(db, "lesson:skill:endgame_rule_of_square", "learn", "seen", title="The rule of the square")
    assert await dp.objective_picks(db, UID, IDEAS) == (
        ["skill:endgame_rule_of_square"], frozenset({"skill:endgame_rule_of_square"}), "The rule of the square")


@pytest.mark.asyncio
async def test_a_seen_repair_takes_focus_over_a_suspected_learn():
    """S11-shaped (9C 1b table): the seen threat Repair leads the picker, not
    the suspected Learn idea."""
    db = _DB()
    await _write(db, "lesson:theme:fork", "learn", "suspected", title="Spotting a fork")
    await _write(db, "lesson:theme:defensive_move", "repair", "seen", kind="does_not_notice", title="Answer the threat")
    assert await dp.objective_picks(db, UID, IDEAS) == (
        ["theme:defensive_move"], frozenset({"theme:defensive_move"}), "Answer the threat")


@pytest.mark.asyncio
async def test_a_suspected_learn_objective_joins_focus_with_its_title():
    db = _DB()
    await _write(db, "lesson:theme:fork", "learn", "suspected", title="Spotting a fork")
    assert await dp.objective_picks(db, UID, IDEAS) == ([], frozenset({"theme:fork"}), "Spotting a fork")


@pytest.mark.asyncio
async def test_topics_that_are_not_map_ideas_give_nothing():
    db = _DB()
    await _write(db, "piece_safety", "repair", "seen", kind="does_not_notice")
    await _write(db, "need:cash_in_a_big_lead", "learn", "suspected")
    await _write(db, "lesson:theme:fork", "repair", "suspected", kind="does_not_notice")   # suspected Repair
    await _write(db, "lesson:theme:skewer", "learn", "seen")                                # not in IDEAS
    assert await dp.objective_picks(db, UID, IDEAS) == ([], frozenset(), None)


@pytest.mark.asyncio
async def test_a_dropped_objective_gives_nothing():
    db = _DB()
    await _write(db, "lesson:theme:fork", "learn", "suspected")
    from services import coaching_relationship as cr
    await cr.record(db, UID, "lesson:theme:fork", "objective_dropped", "objectives",
                    now=T0 + timedelta(days=1), strand="learn", kind="does_not_know")
    assert await dp.objective_picks(db, UID, IDEAS) == ([], frozenset(), None)


@pytest.mark.asyncio
async def test_an_unreadable_memory_gives_the_old_inputs():
    class Broken(_DB):
        def __getitem__(self, name):
            raise RuntimeError("down")
    assert await dp.objective_picks(Broken(), UID, IDEAS) == ([], frozenset(), None)


def test_a_tactic_in_focus_has_words_for_its_reason():
    """REASON_ORDER ranked "focus" for every family, but only First Steps had
    words for it: a tactic in focus raised KeyError and the day card lost its
    curriculum (found by the 9C 1b table, 17 Dec)."""
    assert set(cm.REASON_ORDER) <= set(cm.REASONS)
    ideas = cm.curriculum_map()
    tactic = next(i for i in ideas.values() if i.family == "tactic" and i.teachable and not i.after)
    pick = cm.next_new(ideas, {}, tactic.low, now=T0, family_order=("tactic",),
                       focus={tactic.id}, objective="Spotting a fork")
    if pick and pick["id"] == tactic.id:
        assert pick["reason_code"] == "focus"
        assert pick["reason_text"] == "This is part of what we are working on: spotting a fork."


@pytest.mark.asyncio
async def test_a_confirmed_investigation_gives_the_ideas_he_missed():
    """9D's rook-endings check (agreed shape, 17 Dec): 2 of 3 missed confirms;
    only the ideas of the missed theory positions reach the picker."""
    from services import answer_memory as am
    db = _DB()
    ideas = {"skill:endgame_philidor": object(), "skill:endgame_lucena": object()}
    items = [{"ref": {"kind": "lesson", "id": "rook_endings:own_game"}, "if_right": "drop", "if_wrong": "confirm"},
             {"ref": {"kind": "lesson", "id": "rook_endings:philidor_defence"}, "if_right": "drop",
              "if_wrong": "confirm", "idea": "skill:endgame_philidor"},
             {"ref": {"kind": "lesson", "id": "rook_endings:lucena_moment"}, "if_right": "drop",
              "if_wrong": "confirm", "idea": "skill:endgame_lucena"}]
    await _write(db, "lesson:investigate:rook_endings", "learn", "suspected", investigate=items,
                 decide={"confirm_at": 2, "drop_at": 2})
    assert await dp.objective_picks(db, UID, ideas) == ([], frozenset(), None)   # not a map idea
    for h, (item, right) in enumerate((("rook_endings:own_game", False), ("rook_endings:philidor_defence", True),
                                       ("rook_endings:lucena_moment", False))):
        await am.record_answer(db, UID, "lesson:investigate:rook_endings", item_id=item, correct=right,
                               help_state="none", surface=am.FIND_SURFACE, ref_kind="solve_attempt",
                               now=T0 + timedelta(hours=h + 1))
    assert await dp.objective_picks(db, UID, ideas) == (["skill:endgame_lucena"],
                                                        frozenset({"skill:endgame_lucena"}), "T")


def test_an_idea_id_must_be_a_map_id():
    with pytest.raises(co.ObjectiveRefused, match="bad idea"):
        co.check_objective("lesson:investigate:rook_endings", strand="learn", status="suspected",
                           kind="does_not_know", proposed_by="coach_pass", words={"title": "Rook endings"},
                           investigate=[{"ref": {"kind": "lesson", "id": "x"}, "idea": "Philidor!"}])


def test_a_pick_below_his_window_keeps_its_lesson():
    """Gap 2 option A (9D_gap2_proposal, signed 17 Dec): a confirmed Philidor
    at 1895 used to fall back to the ladder's first lesson (an opening)."""
    pick = {"id": "skill:endgame_philidor", "reason_code": "in_games",
            "reason_text": "You missed this in your games."}
    task = dp.curriculum_lesson_task(pick, 1895)
    assert task["id"] == "lesson:endgame_philidor"
    assert task["url"] == "/endgames/rook_endgames/philidor"
    assert task["text"] == "You missed this in your games. An endgame lesson."     # not "at your level"
    inside = dp.curriculum_lesson_task(pick, 1500)
    assert inside["url"] == task["url"] and inside["text"].endswith("An endgame lesson at your level.")


def test_the_ladder_keeps_its_window():
    """With no pick, the slot's ladder is what it was: only lessons in his window."""
    tree = dp.skill_tree()
    for c in dp.lesson_candidates(1895, set()):
        node = tree[c["id"].split(":", 1)[1]]
        assert node["rating_min"] <= 1895 <= node["rating_max"]
        assert c["text"].endswith("at your level.")
    assert "lesson:endgame_philidor" not in {c["id"] for c in dp.lesson_candidates(1895, set())}
