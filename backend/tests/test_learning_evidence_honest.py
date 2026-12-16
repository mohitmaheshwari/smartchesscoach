"""Step 6, priority 3 (Mohit, 16 Dec): correct the learning evidence.

An "I understand" click is "seen", never mastery. A puzzle on a page that
names the idea first (the theme drill, the placement diagnostic, a First
Steps class in the sitting that taught it) is help, never "alone". Old rows
are read under the new rule; nothing stored is rewritten.
"""
from __future__ import annotations

import asyncio
from dataclasses import asdict
from datetime import datetime, timedelta, timezone

from services import curriculum_map as cm
from services.curriculum_map import IdeaStanding, StudentState

NOW = datetime(2026, 12, 14, 12, tzinfo=timezone.utc)


def _class(cid, passed, days_ago, kind="class"):
    t = NOW - timedelta(days=days_ago)
    return {"class_id": cid, "kind": kind, "passed": passed, "session_id": f"{cid}-{kind}-{days_ago}",
            "started_at": t - timedelta(minutes=10), "finished_at": t,
            "item_state": {"x": {"clean": True, "solved": True}}}


def _next_class(standings, **kw):
    return cm.next_new(cm.curriculum_map(), standings, 500, now=NOW, family_order=("basics",),
                       new_to_chess=True, **kw)


# ----------------------------------------------------------------- the click
def test_the_i_understand_click_no_longer_adds_to_concepts_mastered():
    from services.game_decryption_v5_service import acknowledge_concept

    calls = {"understanding": 0, "memory": 0}

    class _Res:
        modified_count = 1

    class _Coll:
        def __init__(self, name):
            self.name = name

        async def update_one(self, *a, **k):
            calls[self.name] += 1
            return _Res()

    class _DB:
        user_concept_understanding = _Coll("understanding")
        coach_memory = _Coll("memory")

    assert asyncio.run(acknowledge_concept(_DB(), "u1", "pin")) is True
    assert calls == {"understanding": 1, "memory": 0}


def test_a_concepts_mastered_entry_alone_is_seen_not_learned():
    from services.coach_memory import SkillProgress
    from services.engine2_skill_builder import _is_learned

    learning = {"concepts_mastered": ["endgame_rule_of_square"]}
    assert cm.skill_learned(learning, "endgame_rule_of_square") == (False, 1)

    class _Mem:
        class learning:                                        # noqa: N801
            openings_learned, traps_learned, endgames_learned = [], [], []
            concepts_mastered = ["endgame_rule_of_square"]
            skills = []

    assert not _is_learned(_Mem, "endgame_rule_of_square")
    # A real graduation keeps counting: a learned SkillProgress behind it.
    sp = SkillProgress(skill_id="endgame_rule_of_square", skill_type="concept", outcomes=["correct"], seen=1,
                       correct=1)
    assert sp.is_learned()
    backed = {**learning, "skills": [asdict(sp)]}
    assert cm.skill_learned(backed, "endgame_rule_of_square")[0] is True
    _Mem.learning.skills = [sp]
    assert _is_learned(_Mem, "endgame_rule_of_square")


# ------------------------------------------------------------ the theme drill
def test_three_right_theme_drill_answers_never_make_the_idea_his_own():
    rows = [{"puzzle_id": f"p{i}", "correct": True, "at": NOW - timedelta(minutes=10 - i),
             "topic": "theme-fork"} for i in range(3)]
    st = cm.build_standings(cm.curriculum_map(), rows, {}, {}, {})["theme:fork"]
    assert st.state == StudentState.CAN_DO_WITH_HELP and not st.established
    earlier = [{**r, "assisted": True} for r in rows[:2]]
    assert cm.learning_steps(earlier, "p2", True, NOW, assisted=cm.is_assisted("theme-fork")) == \
        ["practised_with_help"]


def test_drill_answers_in_coach_memory_are_not_counted_twice_on_the_day_card():
    """The day card reads the drill from puzzle_attempts; its coach-memory
    copies (surface "curriculum") must not count again, even coded right alone."""
    memory = [{"user_id": "u1", "topic_key": "lesson:theme:fork", "events": [
        {"type": "practised_with_help", "at": NOW - timedelta(minutes=i), "surface": "curriculum",
         "answer": "right_alone", "ref": {"kind": "puzzle", "id": f"p{i}"}} for i in range(3)]}]
    st = cm.build_standings(cm.curriculum_map(), [], {}, {}, {}, memory_topics=memory)
    assert "theme:fork" not in st or not st["theme:fork"].established


def test_drill_answer_codes():
    assert cm.drill_answer_code(False, True, True) == "wrong"
    assert cm.drill_answer_code(True, True, True) == "right_with_help"
    assert cm.drill_answer_code(True, False, False) == "right_with_help"      # a retry
    assert cm.drill_answer_code(True, False, True) == "right_alone"           # study/theme never reach this


# ---------------------------------------------------------- First Steps classes
def test_a_pass_opens_the_next_class_but_the_class_is_not_established():
    st = cm.standing_from_sessions([_class("rook", True, 1)])
    assert st.moved_on and not st.established and st.state == StudentState.CAN_DO_WITH_HELP
    assert _next_class({"steps:rook": st})["id"] == "steps:bishop"


def test_a_right_recall_days_later_establishes_the_class():
    st = cm.standing_from_sessions([_class("captures", True, 5), _class("captures", True, 1, "recall")])
    assert st.established and st.state == StudentState.CAN_DO_ALONE
    soon = cm.standing_from_sessions([_class("captures", True, 2), _class("captures", True, 1, "recall")])
    assert not soon.established                                # one day later is not recall


def test_a_beginner_goes_through_every_class_in_order_with_passes_only():
    order = [i.id for i in sorted(cm.curriculum_map().values(), key=lambda i: i.order) if i.family == "basics"]
    sessions, seen, standings = {}, [], {}
    for _ in range(len(order) + 2):
        pick = _next_class(standings, practice_offered=set(seen))
        if not pick or pick.get("practice"):
            break
        assert pick["id"] not in seen, f"{pick['id']} served again after its pass"
        seen.append(pick["id"])
        cid = pick["id"].split(":", 1)[1]
        sessions[pick["id"]] = [_class(cid, True, 1)]
        standings = {k: cm.standing_from_sessions(v) for k, v in sessions.items()}
    assert seen == order
    assert not any(st.established for st in standings.values())


def test_class_steps_carry_answer_codes(monkeypatch):
    from services import coaching_relationship as cr

    calls = []

    async def fake_record_once(db, user_id, topic_key, event_type, surface, *, ref=None, now=None, **kw):
        calls.append((event_type, kw.get("answer"), kw.get("assisted")))
        return {"type": event_type}

    async def no_sessions(db, user_id):
        return []

    monkeypatch.setattr(cr, "record_once", fake_record_once)
    monkeypatch.setattr(cm, "class_sessions", no_sessions)
    asyncio.run(cm.record_class_step(None, "u1", _class("captures", True, 1)))
    assert calls == [("introduced", "right_with_help", True), ("practised_with_help", "right_with_help", True)]
    assert cm.class_answer_code(_class("captures", False, 1)) == "wrong"
    assert cm.class_answer_code(_class("captures", True, 1, "practice")) == "completed"


def test_a_passed_class_opens_the_tactic_that_follows_it():
    """Merge with journey-b-prerequisites: the checkmate class has no look
    back, so it is never done alone. Its pass must still count as the shown
    prerequisite of mate in one, or a beginner below the window never gets it."""
    ideas = cm.curriculum_map()
    passed = IdeaStanding(state=StudentState.CAN_DO_WITH_HELP, passed_at=datetime(2026, 12, 15, tzinfo=timezone.utc))
    assert not passed.established
    idea = ideas["theme:mate_in_one"]
    assert idea.after == ("steps:checkmate",)
    assert cm.prerequisites_shown(idea, {"steps:checkmate": passed})
    ready = [r.id for r in cm.ready_ideas(ideas, {"steps:checkmate": passed}, 400, "tactic", needs=frozenset())]
    assert "theme:mate_in_one" in ready
    # A tactic prerequisite still has to be done alone: a pass-like standing is not enough.
    tactic = next(i for i in ideas.values() if i.family == "tactic" and i.after
                  and all(p.startswith("theme:") for p in i.after))
    assert not cm.prerequisites_shown(tactic, {p: passed for p in tactic.after})
