"""The diagnostic feeds coach memory, and knowledge meets games.

A diagnostic answer writes learning steps by the curriculum's own rule
(curriculum_map.learning_steps), so 2 of 2 right is practice, never "alone"
(coordinator, 14 Dec). A game topic reads the lessons that teach it, so a
student who did forks alone and then misses forks in games is asked why,
not taught forks again (master §18).
"""
from datetime import timedelta

import pytest

from services import coaching_relationship as cr
from services.curriculum_map import curriculum_map
from tests.test_coaching_relationship_read import T0, UID, _DB, _game, stubs  # noqa: F401

STARTED = "2026-12-01T09:00:00+00:00"


def _attempt(n, concept, verdict, pid=None):
    return {"puzzle_id": pid or f"p{n}", "concept": concept, "tier": "mid", "verdict": verdict,
            "attempted_at": (T0 - timedelta(days=2) + timedelta(minutes=n)).isoformat()}


async def _answer(db, session, attempt, themes=None):
    steps = await cr.diagnostic_answered(db, UID, session, attempt, themes)
    session["attempts"].append(attempt)
    return steps


def _events(db, key):
    doc = next((d for d in db["coaching_topics"].docs if d["topic_key"] == key), None)
    return [e["type"] for e in (doc or {}).get("events") or []]


# ------------------------------------------------------------------ mapping

def test_every_lesson_the_diagnostic_names_is_on_the_curriculum():
    ids = set(curriculum_map())
    targets = list(cr._DIAGNOSTIC_TOPIC.values()) + [t for _, t in cr._DIAGNOSTIC_MATE_THEMES]
    for t in targets:
        assert t.startswith("lesson:") is False or t[len("lesson:"):] in ids, t
    for lessons in cr._LESSONS_FOR.values():
        for t in lessons:
            assert t[len("lesson:"):] in ids, t


def test_concepts_without_a_topic_write_nothing():
    for concept in ("calculation", "opening", "endgame", "winning_technique", ""):
        assert cr.diagnostic_topic(concept) is None
    assert cr.diagnostic_topic("fork") == "lesson:theme:fork"
    assert cr.diagnostic_topic("threat_response") == "opponent_threats"
    assert cr.diagnostic_topic("mate_patterns", ["mateIn1", "backRankMate"]) == "lesson:theme:back_rank_mate"
    assert cr.diagnostic_topic("mate_patterns", ["mateIn1"]) == "lesson:theme:mate_in_one"
    assert cr.diagnostic_topic("mate_patterns", ["exposedKing"]) is None


# ------------------------------------------------------------------ the hook

@pytest.mark.asyncio
async def test_two_of_two_right_is_practice_not_alone():
    db = _DB()
    s = {"started_at": STARTED, "attempts": []}
    assert await _answer(db, s, _attempt(1, "fork", "UNDERSTOOD")) == ["introduced", "practised_with_help"]
    assert await _answer(db, s, _attempt(2, "fork", "UNDERSTOOD")) == ["practised_with_help"]
    assert _events(db, "lesson:theme:fork") == ["introduced", "practised_with_help", "practised_with_help"]
    assert not cr.knows_idea("missed_tactic", db["coaching_topics"].docs)
    doc = db["coaching_topics"].docs[0]
    assert {e["ref"]["kind"] for e in doc["events"]} == {"diagnostic_attempt"}
    assert {e["surface"] for e in doc["events"]} == {"diagnostic"}


@pytest.mark.asyncio
async def test_ungraded_and_untopical_answers_write_nothing():
    db = _DB()
    s = {"started_at": STARTED, "attempts": []}
    assert await _answer(db, s, _attempt(1, "fork", "UNGRADED")) == []
    assert await _answer(db, s, _attempt(2, "calculation", "UNDERSTOOD")) == []
    assert await _answer(db, s, _attempt(3, "endgame", "MISSING")) == []
    assert db["coaching_topics"].docs == []
    # The ungraded fork answer is not "earlier": the first graded one introduces.
    assert await _answer(db, s, _attempt(4, "fork", "MISSING")) == ["introduced", "practised_with_help"]


@pytest.mark.asyncio
async def test_a_reload_does_not_write_twice_and_introduced_is_once_per_topic():
    db = _DB()
    await cr.record(db, UID, "lesson:theme:pin", "introduced", "curriculum", now=T0 - timedelta(days=5))
    s = {"started_at": STARTED, "attempts": []}
    a = _attempt(1, "pin", "PARTIAL")
    assert await cr.diagnostic_answered(db, UID, s, a) == ["practised_with_help"]
    await cr.diagnostic_answered(db, UID, s, a)           # the same answer again
    assert _events(db, "lesson:theme:pin") == ["introduced", "practised_with_help"]


@pytest.mark.asyncio
async def test_mate_answers_count_per_lesson_using_the_pool_themes():
    db = _DB()
    db["diagnostic_pool"].docs += [{"puzzle_id": "m1", "themes": ["mateIn1"]},
                                   {"puzzle_id": "m2", "themes": ["backRankMate", "mateIn1"]}]
    s = {"started_at": STARTED, "attempts": []}
    assert await _answer(db, s, _attempt(1, "mate_patterns", "UNDERSTOOD", "m1"), ["mateIn1"]) \
        == ["introduced", "practised_with_help"]
    # A different lesson: introduced again, on its own topic.
    assert await _answer(db, s, _attempt(2, "mate_patterns", "UNDERSTOOD", "m2"),
                         ["backRankMate", "mateIn1"]) == ["introduced", "practised_with_help"]


@pytest.mark.asyncio
async def test_the_hook_never_raises():
    class Broken:
        def __getitem__(self, name):
            raise RuntimeError("db down")
    s = {"started_at": STARTED, "attempts": []}
    assert await cr.diagnostic_answered(Broken(), UID, s, _attempt(1, "fork", "MISSING")) == []


# ------------------------------------------------------------------ knowledge meets games

def test_a_game_topic_reads_the_lessons_that_teach_it():
    topics = [{"topic_key": "lesson:theme:fork", "events": [{"type": "shown_independently"}]}]
    assert cr.knows_idea("missed_tactic", topics) and cr.knows_idea("fork", topics)
    assert not cr.knows_idea("piece_safety", topics)
    assert not cr.knows_idea("missed_tactic", [{"topic_key": "lesson:theme:pin",
                                                "events": [{"type": "shown_independently"}]}])
    assert cr.knows_idea("opponent_threats", [{"topic_key": "opponent_threats", "events": [{"type": "recalled"}]}])


def _missed_fork(gid, ply):
    # A miss costs something: a skipped fork with no engine grade is "cannot
    # tell" (scope_tactic_miss_costs.md, 15 Dec).
    return {"user_id": UID, "game_id": gid, "ply": ply, "color": "white",
            "execution_quality": "mistake", "cp_loss": 180,
            "tactic_opportunity": {"fork": {"eligible": True, "fires": True}}}


async def _two_games_with_missed_forks(db, stubs):
    db["games"].docs += [_game("g1", T0 + timedelta(days=1)), _game("g2", T0 + timedelta(days=2))]
    db["move_observations"].docs += [_missed_fork("g1", 17), _missed_fork("g2", 23)]
    stubs["moments"] = [{"game_id": "g2", "ply": 23, "pattern": "fork"},
                        {"game_id": "g1", "ply": 17, "pattern": "fork"}]
    return await cr.next_conversation(db, UID, now=T0 + timedelta(days=3))


@pytest.mark.asyncio
async def test_fork_alone_then_two_missed_forks_asks_why_not_teaches(stubs):
    """Coordinator's case 1: forks done alone (as the curriculum writes it),
    then forks missed in 2 later games -> own-game positions, no new lesson."""
    db = _DB()
    # Three forks found first in his own games (Game Review), right alone.
    for i, step in enumerate(("introduced", "practised_with_help", "shown_independently")):
        await cr.record(db, UID, "lesson:theme:fork", step, "game_review_find",
                        ref={"kind": "solve_attempt", "id": f"g{i}_m12"}, now=T0 - timedelta(days=1),
                        answer="right_alone", assisted=False)
    out = await _two_games_with_missed_forks(db, stubs)
    assert out["pick"] == "teaching_moment" and out["topic"]["key"] == "missed_tactic"
    assert out["method"] == "own_game_positions"
    sel = [e for e in db["coaching_topics"].docs if e["topic_key"] == "missed_tactic"][0]["events"]
    assert [e.get("method") for e in sel if e["type"] == "selected"] == ["own_game_positions"]


@pytest.mark.asyncio
async def test_forks_done_alone_only_in_the_theme_drill_are_taught_not_asked_why(stubs):
    """Step 6: the drill page names the theme, so its old "done alone" is
    help: two missed forks later get the idea explained, not "why not"."""
    db = _DB()
    for step in ("introduced", "practised_with_help", "shown_independently"):
        await cr.record(db, UID, "lesson:theme:fork", step, "curriculum",
                        ref={"kind": "solve_attempt", "id": f"a_{step}"}, now=T0 - timedelta(days=1))
    out = await _two_games_with_missed_forks(db, stubs)
    assert out["topic"]["key"] == "missed_tactic" and out["method"] == "explain_idea"


@pytest.mark.asyncio
async def test_three_right_diagnostic_answers_write_no_done_alone():
    """Step 6: the diagnostic heads each puzzle with the idea it tests, so
    even three right answers are help, each with its answer code."""
    db = _DB()
    s = {"started_at": STARTED, "attempts": []}
    for i in range(1, 4):
        await _answer(db, s, _attempt(i, "fork", "UNDERSTOOD"))
    events = [e for d in db["coaching_topics"].docs if d["topic_key"] == "lesson:theme:fork" for e in d["events"]]
    assert not any(e["type"] in cr.KNOWS_EVENTS for e in events)
    assert {e.get("answer") for e in events} == {"right_with_help"}


@pytest.mark.asyncio
async def test_diagnostic_answers_alone_do_not_make_him_know_it(stubs):
    """Coordinator's case 2: only the diagnostic's 2 of 2 -> the idea is taught."""
    db = _DB()
    s = {"started_at": STARTED, "attempts": []}
    await _answer(db, s, _attempt(1, "fork", "UNDERSTOOD"))
    await _answer(db, s, _attempt(2, "fork", "UNDERSTOOD"))
    out = await _two_games_with_missed_forks(db, stubs)
    assert out["pick"] == "teaching_moment" and out["topic"]["key"] == "missed_tactic"
    assert out["method"] == "explain_idea"


@pytest.mark.asyncio
async def test_one_missed_fork_is_not_enough(stubs):
    db = _DB()
    await cr.record(db, UID, "lesson:theme:fork", "shown_independently", "curriculum",
                    ref={"kind": "solve_attempt", "id": "a1"}, now=T0 - timedelta(days=1))
    db["games"].docs.append(_game("g1", T0 + timedelta(days=1)))
    db["move_observations"].docs.append(_missed_fork("g1", 17))
    stubs["moments"] = [{"game_id": "g1", "ply": 17, "pattern": "fork"}]
    out = await cr.next_conversation(db, UID, now=T0 + timedelta(days=3))
    assert out["method"] == "explain_idea"


@pytest.mark.asyncio
async def test_praise_picks_carry_no_method(stubs):
    db = _DB()
    db["games"].docs.append(_game("g1", T0 + timedelta(days=1)))
    stubs["strengths"] = [{"game_id": "g1", "ply": 17, "move_number": 9, "move_san": "Nd5",
                           "kind": "punished_opponent_blunder", "topic_key": "missed_tactic", "praise": True}]
    out = await cr.next_conversation(db, UID, now=T0 + timedelta(days=3))
    assert out["pick"] == "good_decision" and out["method"] is None
