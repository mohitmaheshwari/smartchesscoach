"""Journey B by prerequisites (Milestone 1 Step 6, Mohit 16 Dec).

New learning is picked by prerequisites the student has SHOWN (done alone, or
used in his own games), not by his rating; the rating window is the fallback
when there is no evidence. "Seen" alone (playing an opening) never starts a
skill lesson. Coach games never make an idea known."""
import asyncio
import random
from datetime import datetime, timezone

import services.curriculum_map as cm
import services.idea_knowledge as ik
from services.curriculum_map import IdeaStanding, StudentState

NOW = datetime(2026, 12, 16, tzinfo=timezone.utc)
DONE = IdeaStanding(state=StudentState.CAN_DO_ALONE, established_at=datetime(2026, 12, 1, tzinfo=timezone.utc))
# S04 (580): the nine ideas his stored records establish (cohort copy, 16 Dec).
S04_SHOWN = ["skill:defend_scholars_mate", "skill:endgame_rule_of_square", "skill:mate_kq_vs_k",
             "skill:mate_kr_vs_k", "theme:back_rank_mate", "theme:discovered_attack",
             "theme:hanging_piece", "theme:mate_in_one", "theme:pin"]
S04_MISSED = ["theme:fork", "theme:skewer"]


def _s04():
    return {i: DONE for i in S04_SHOWN}


def test_s04_gets_a_new_idea_built_on_what_he_has_shown():
    ideas = cm.curriculum_map()
    pick = cm.next_new(ideas, _s04(), 580, now=NOW, family_order=("tactic",), missed=S04_MISSED,
                       needs=frozenset())
    assert pick is not None
    assert pick["id"] in S04_MISSED and pick["reason_code"] == "in_games"
    # Above his old ceiling (580 + 350): only his shown prerequisites put it in reach.
    assert ideas[pick["id"]].low > 580 + cm.CEILING_ABOVE


def test_without_evidence_the_rating_window_still_decides():
    ideas = cm.curriculum_map()
    ready = cm.ready_ideas(ideas, {}, 1200, "tactic", needs=frozenset())
    assert ready and all(cm._in_window(i, 1200) for i in ready)


def test_a_presumed_prerequisite_is_not_evidence():
    ideas = cm.curriculum_map()
    idea = next(i for i in ideas.values() if i.family == "tactic" and i.after)
    assert not cm.prerequisites_shown(idea, {})
    assert cm.prerequisites_shown(idea, {p: DONE for p in idea.after})


def test_first_steps_classes_keep_their_own_rule():
    ideas = cm.curriculum_map()
    for idea in ideas.values():
        if idea.family == "basics":
            assert not cm.prerequisites_shown(idea, {p: DONE for p in idea.after})


def test_seen_alone_never_starts_a_skill_lesson():
    last = datetime(2026, 12, 15, tzinfo=timezone.utc)
    assert cm.standing_from_skill(False, 300, (False, last)).state == StudentState.NEW
    st = cm.standing_from_skill(False, 3, (True, last))
    assert st.state == StudentState.LEARNING and st.last_practised == last
    # Older callers keep the old reading.
    assert cm.standing_from_skill(False, 5).state == StudentState.LEARNING


def _learning(**skills):
    return {"skills": [{"skill_id": k, "skill_type": "opening", "seen": v[0], "correct": v[1], "wrong": v[2],
                        "outcomes": ["seen"] * min(v[0], 10), "last_seen": "2026-12-15T10:00:00+00:00"}
                       for k, v in skills.items()]}


def test_s10_openings_he_only_plays_become_reachable():
    ideas = cm.curriculum_map()
    learning = _learning(opening_caro_kann_black=(41, 0, 0), opening_sicilian_black=(300, 0, 0))
    st = cm.build_standings(ideas, [], {}, {}, learning)
    assert st["skill:opening_caro_kann_black"].state == StudentState.NEW
    assert st["skill:opening_sicilian_black"].state == StudentState.NEW
    ready = {i.id for i in cm.ready_ideas(ideas, st, 2065, "knowledge", needs=frozenset())}
    assert "skill:opening_sicilian_black" in ready
    assert not [k for k, v in st.items() if v.state in cm.IN_PROGRESS and v.last_practised is None]


def test_a_graded_skill_lesson_is_continued():
    ideas = cm.curriculum_map()
    st = cm.build_standings(ideas, [], {}, {}, _learning(opening_sicilian_black=(5, 1, 1)))
    pick = cm.next_new(ideas, st, 2065, now=NOW, family_order=("knowledge",), needs=frozenset())
    assert pick["id"] == "skill:opening_sicilian_black" and pick["reason_code"] == "continue"


def _tag(kind):
    return {"motif": "fork", "kind": kind}


def test_coach_games_never_make_an_idea_known():
    obs = [{"game_id": "coach1", "tactic_tags": [_tag("found"), _tag("found")]},
           {"game_id": "coach2", "tactic_tags": [_tag("found")]}]
    rec = ik.own_games_state(ik.record(obs, ()), obs, own_ids=["own1"])
    assert rec["fork"]["state"] == "knows" and rec["fork"]["own_games_state"] == "unseen"
    assert not cm.standing_from_attempts([], rec["fork"]).established
    rec = ik.own_games_state(ik.record(obs, ()), obs, own_ids=["coach1", "coach2"])
    assert cm.standing_from_attempts([], rec["fork"]).state == StudentState.USED_IN_GAMES


def test_day_plan_passes_only_his_own_games_as_own(monkeypatch):
    from services import daily_plan as dp

    seen = {}

    async def fake_load(db, user_id, ids, own_ids=None):
        seen["ids"], seen["own"] = list(ids), list(own_ids)
        return {}

    monkeypatch.setattr(ik, "load", fake_load)
    games = [{"game_id": "a", "is_analyzed": True, "platform": "chess.com"},
             {"game_id": "b", "is_analyzed": True, "platform": "coach"},
             {"game_id": "c", "is_analyzed": True, "platform": "lichess", "rated": False},
             {"game_id": "d", "is_analyzed": False, "platform": "lichess"}]
    asyncio.run(dp._idea_record(None, "u", games))
    assert seen == {"ids": ["a", "b", "c"], "own": ["a"]}


def test_same_input_same_output():
    ideas = cm.curriculum_map()
    st = {**_s04(), **cm.build_standings(ideas, [], {}, {}, _learning(opening_caro_kann_black=(41, 0, 0)))}
    first = cm.next_new(ideas, st, 580, now=NOW, missed=S04_MISSED, needs=frozenset())
    rng = random.Random(7)
    for _ in range(3):
        i_items, s_items = list(ideas.items()), list(st.items())
        rng.shuffle(i_items)
        rng.shuffle(s_items)
        again = cm.next_new(dict(i_items), dict(s_items), 580, now=NOW, missed=S04_MISSED, needs=frozenset())
        assert again == first
