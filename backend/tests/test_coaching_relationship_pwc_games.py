"""What the student did in Play with Coach games reaches coach memory
(coordinator-approved 14 Dec), kept apart from independent games.

  assisted (coach mode, coach_helped, or no mode)  -> practised_with_help
  unassisted test, >= IMPROVING_MIN_CHANCES, all kept -> shown_independently
  unassisted test otherwise                         -> checkpoint_checked
  just_play                                         -> nothing
Coach games never change the watch's verdict or `this_week`.
"""
from datetime import datetime, timedelta, timezone

import pytest

from services import coaching_relationship as cr
from tests.test_coaching_relationship_read import _DB, stubs  # noqa: F401

USER = "u1"
ADVICE = datetime(2026, 12, 1, 9, 0, tzinfo=timezone.utc)
NOW = ADVICE + timedelta(days=6)


def _game(gid, day, platform="lichess", session=None, mode=None, helped=False):
    g = {"user_id": USER, "game_id": gid, "is_analyzed": True, "platform": platform, "rated": True,
         "user_color": "white", "played_at_utc": ADVICE + timedelta(days=day),
         "analyzed_at": ADVICE + timedelta(days=day, minutes=5)}
    if session:
        g["coach_session_id"] = session
    if mode:
        g["pic_evidence"] = {"evidence_mode": mode}
    if helped:
        g["coach_helped"] = True
    return g


def _safety(gid, ply, handled):
    return {"user_id": USER, "game_id": gid, "ply": ply, "color": "white",
            "destination_safety_exact": {"eligible": True, "outcome": "handled" if handled else "miss"}}


async def _watched_db():
    db = _DB()
    await cr.record(db, USER, "piece_safety", "advice_given", "home_2", now=ADVICE)
    return db


def _add(db, game, outcomes):
    db["games"].docs.append(game)
    for i, handled in enumerate(outcomes):
        db["move_observations"].docs.append(_safety(game["game_id"], 9 + 2 * i, handled))


def _events(db, key="piece_safety", kind=None):
    doc = next(d for d in db["coaching_topics"].docs if d["topic_key"] == key)
    return [e for e in doc["events"] if kind is None or e["type"] == kind]


def test_the_mode_of_a_game():
    assert cr.coach_game_mode({"platform": "lichess"}) is None
    assert cr.coach_game_mode({"platform": "coach"}) == "assisted"                 # no mode: fails closed
    assert cr.coach_game_mode({"platform": "coach", "pic_evidence": {"evidence_mode": "practice_assisted"}}) == "assisted"
    assert cr.coach_game_mode({"platform": "coach", "pic_evidence": {"evidence_mode": "checkpoint_unassisted"}}) \
        == "checkpoint"
    assert cr.coach_game_mode({"platform": "coach", "coach_helped": True,
                               "pic_evidence": {"evidence_mode": "checkpoint_unassisted"}}) == "assisted"
    assert cr.coach_game_mode({"platform": "coach", "pic_evidence": {"evidence_mode": "just_play"}}) is None


def test_the_event_from_the_chances():
    kept = {"outcome": "handled"}
    miss = {"outcome": "missed"}
    floor = cr.IMPROVING_MIN_CHANCES
    assert cr.coach_game_event("assisted", [kept] * 5) == "practised_with_help"   # helped: never "knows"
    assert cr.coach_game_event("checkpoint", [kept] * floor) == "shown_independently"
    assert cr.coach_game_event("checkpoint", [kept] * (floor - 1)) == "checkpoint_checked"
    assert cr.coach_game_event("checkpoint", [kept] * floor + [miss]) == "checkpoint_checked"
    assert cr.coach_game_event("checkpoint", []) is None
    assert cr.coach_game_event(None, [kept]) is None


@pytest.mark.asyncio
async def test_each_kind_of_coach_game(stubs):
    db = await _watched_db()
    _add(db, _game("c1", 1, "coach", "s1", "practice_assisted"), [True, True, True])
    _add(db, _game("c2", 2, "coach", "s2", "checkpoint_unassisted"), [True, True, True])
    _add(db, _game("c3", 3, "coach", "s3", "checkpoint_unassisted"), [True, False])
    _add(db, _game("c4", 4, "coach", "s4", "just_play"), [False, False])
    _add(db, _game("c5", 4, "coach", "s5", "checkpoint_unassisted", helped=True), [True, True, True])
    await cr.academy_watch(db, USER, now=NOW)
    by_session = {e["ref"]["id"]: e for e in _events(db) if e.get("surface") == "pwc"}
    assert {k: (v["type"], v["assisted"], v["counts"]) for k, v in by_session.items()} == {
        "s1": ("practised_with_help", True, {"chances": 3, "handled": 3, "missed": 0}),
        "s2": ("shown_independently", False, {"chances": 3, "handled": 3, "missed": 0}),
        "s3": ("checkpoint_checked", False, {"chances": 2, "handled": 1, "missed": 1}),
        "s5": ("practised_with_help", True, {"chances": 3, "handled": 3, "missed": 0}),
    }
    assert by_session["s2"]["games"] == ["c2"]


@pytest.mark.asyncio
async def test_coach_games_never_change_the_verdict_or_this_week(stubs):
    db = await _watched_db()
    _add(db, _game("g1", 1), [False])                                        # his own game: one miss
    _add(db, _game("c1", 2, "coach", "s1", "checkpoint_unassisted"), [True, True, True, True])
    verdicts = await cr.academy_watch(db, USER, now=NOW)
    assert {k: verdicts["piece_safety"][k] for k in ("verdict", "chances", "missed")} == \
        {"verdict": "repeated", "chances": 1, "missed": 1}
    carry = cr.week_carry(db["coaching_topics"].docs, NOW + timedelta(hours=1))["carry"][0]
    assert carry["this_week"] == {"chances": 1, "handled": 0, "missed": 1}
    assert carry["games_showed"] == "repeated"


@pytest.mark.asyncio
async def test_a_coach_game_writes_once(stubs):
    db = await _watched_db()
    game = _game("c1", 1, "coach", "s1", "practice_assisted")
    _add(db, game, [True])
    for _ in range(2):
        await cr._coach_games_seen(db, USER, "piece_safety", [game], db["move_observations"].docs, NOW)
    assert len(_events(db, kind="practised_with_help")) == 1


@pytest.mark.asyncio
async def test_knows_the_idea_only_from_an_unassisted_test(stubs):
    db = await _watched_db()
    _add(db, _game("c1", 1, "coach", "s1", "practice_assisted"), [True, True, True, True])
    _add(db, _game("c2", 2, "coach", "s2", "checkpoint_unassisted"), [True, True])
    await cr.academy_watch(db, USER, now=NOW)
    assert not cr.knows_idea("piece_safety", db["coaching_topics"].docs)
    _add(db, _game("c3", 3, "coach", "s3", "checkpoint_unassisted"), [True, True, True])
    await cr.academy_watch(db, USER, now=NOW + timedelta(days=1))
    topics = db["coaching_topics"].docs
    assert cr.knows_idea("piece_safety", topics)
    # Knows it in a test, misses it in real games: own-game positions, not more explaining.
    assert cr.next_method(answer=None, knows=cr.knows_idea("piece_safety", topics), practice_missed=0,
                          game_missed=2, line_wrong=False, methods_given=[]) == "own_game_positions"


@pytest.mark.asyncio
async def test_coach_games_on_an_unwatched_topic_write_nothing(stubs):
    db = _DB()
    _add(db, _game("c1", 1, "coach", "s1", "checkpoint_unassisted"), [True, True, True])
    assert await cr.academy_watch(db, USER, now=NOW) == {}
    assert db["coaching_topics"].docs == []
