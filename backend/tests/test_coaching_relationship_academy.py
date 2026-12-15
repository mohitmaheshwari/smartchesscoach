"""The academy's weekly report reaches coach memory (master §33): the habit a
report names becomes a watched topic, homework on it is practice, and the
games of the following weeks are judged by the existing watch, so the parent
can be told "still working on it" instead of a new habit every Monday.

One invented child, three weekly reports, real positions for the homework;
the same hook functions routes/academy.py calls."""
from datetime import datetime, timedelta, timezone

import pytest

from services import coaching_relationship as cr
from services.academy_service import carry_section
from tests.test_coaching_relationship_read import _DB, stubs  # noqa: F401

CHILD = "child_1"
WEEK1 = datetime(2026, 11, 30, 9, 0, tzinfo=timezone.utc)      # Monday
# 3.Ng5?: the knight can be taken by the queen. A slip that IS the habit.
HANG = {"fen": "rnbqkbnr/ppp2ppp/3p4/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq - 0 3", "played_uci": "f3g5"}
# 2.Nf3: a quiet developing move. A "slip" that is no habit at all.
QUIET = {"fen": "rnbqkbnr/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 2", "played_uci": "g1f3"}


def _game(gid, played):
    return {"user_id": CHILD, "game_id": gid, "is_analyzed": True, "platform": "lichess",
            "rated": True, "user_color": "white", "played_at_utc": played,
            "analyzed_at": played + timedelta(minutes=5)}


def _safety(gid, ply, handled):
    return {"user_id": CHILD, "game_id": gid, "ply": ply, "color": "white",
            "destination_safety_exact": {"eligible": True, "outcome": "handled" if handled else "miss"}}


def _types(db, key="piece_safety"):
    doc = next((d for d in db["coaching_topics"].docs if d["topic_key"] == key), None)
    return [e["type"] for e in (doc or {}).get("events") or []]


def _parent(week):
    """The report's "Week by week" section, as the parent reads it."""
    item = next(c for c in week["carry"] if c["key"] == "piece_safety")
    section = carry_section("Asha", item)
    return [section["headline"], *section["lines"]]


def test_the_habits_map_to_the_topics_that_count_them():
    assert cr.ACADEMY_TOPIC == {"piece_left_takeable": "piece_safety",
                                "piece_left_attacked": "opponent_threats"}
    for key in cr.ACADEMY_TOPIC.values():
        assert cr.chance_field_exists(key)


def test_homework_is_practice_only_when_the_slip_is_the_habit():
    assert cr.academy_homework_topic(HANG) == "piece_safety"
    assert cr.academy_homework_topic(QUIET) is None
    assert cr.academy_homework_topic(None) is None


@pytest.mark.asyncio
async def test_an_unknown_habit_or_no_report_writes_nothing():
    db = _DB()
    assert await cr.academy_report_sent(db, CHILD, "something_else", "rep_1") == []
    assert await cr.academy_report_sent(db, CHILD, None, "rep_1") == []
    assert await cr.academy_report_sent(db, CHILD, "piece_left_takeable", None) == []
    assert await cr.academy_homework(db, CHILD, QUIET, "try_1", finished=True) is None
    assert db["coaching_topics"].docs == []


@pytest.mark.asyncio
async def test_no_watched_topic_reads_no_games():
    class NoGames(_DB):
        def __getitem__(self, name):
            assert name != "games", "the watch must not read games for a child with nothing watched"
            return super().__getitem__(name)
    assert await cr.academy_watch(NoGames(), CHILD, now=WEEK1) == {}


@pytest.mark.asyncio
async def test_three_weekly_reports_for_one_child(stubs):
    db = _DB()
    # Week 1: the report names "moves a piece where it can be taken".
    sent1 = WEEK1 + timedelta(days=6)
    assert await cr.academy_report_sent(db, CHILD, "piece_left_takeable", "rep_w1", now=sent1) \
        == ["presented", "advice_given"]
    assert await cr.academy_homework(db, CHILD, HANG, "try_1", finished=False, now=sent1 + timedelta(hours=2)) \
        == "practice_started"
    assert await cr.academy_homework(db, CHILD, HANG, "try_1", finished=True, now=sent1 + timedelta(hours=2)) \
        == "practice_completed"
    # The same report approved twice (a double click) writes nothing new.
    assert await cr.academy_report_sent(db, CHILD, "piece_left_takeable", "rep_w1", now=sent1) == []
    week1 = cr.week_carry(db["coaching_topics"].docs, sent1 + timedelta(hours=3))
    assert [(c["key"], c["weeks"], c["games_showed"]) for c in week1["carry"]] == [("piece_safety", 1, None)]
    assert _parent(week1) == ["Asha started working on this this week: not moving a piece where it can be taken.",
                              "No games were read this week. We will look again next week."]

    # Week 2: three games, the habit still there in two of them.
    w2 = WEEK1 + timedelta(days=7)
    for i, handled in enumerate((False, True, False)):
        db["games"].docs.append(_game(f"w2g{i}", w2 + timedelta(days=i + 1)))
        db["move_observations"].docs.append(_safety(f"w2g{i}", 15, handled))
    built2 = w2 + timedelta(days=6)
    v2 = await cr.academy_watch(db, CHILD, now=built2)
    assert v2["piece_safety"]["chances"] == 3 and v2["piece_safety"]["missed"] == 2
    await cr.academy_report_sent(db, CHILD, "piece_left_takeable", "rep_w2", now=built2)
    week2 = cr.week_carry(db["coaching_topics"].docs, built2 + timedelta(hours=1))
    c2 = week2["carry"][0]
    assert (c2["key"], c2["weeks"]) == ("piece_safety", 2)
    assert c2["games_showed"] == "mixed" and c2["this_week"] == {"chances": 3, "handled": 1, "missed": 2}
    assert _parent(week2) == ["Asha has been working on this for two weeks: not moving a piece where it can be taken.",
                              "In this week's games, Asha kept it safe some of the time, not every time."]

    # Week 3: three games, the piece kept safe every time.
    w3 = WEEK1 + timedelta(days=14)
    for i in range(3):
        db["games"].docs.append(_game(f"w3g{i}", w3 + timedelta(days=i + 1)))
        db["move_observations"].docs.append(_safety(f"w3g{i}", 17, True))
    built3 = w3 + timedelta(days=6)
    v3 = await cr.academy_watch(db, CHILD, now=built3)
    # The verdict counts every chance since the advice: 4 of 6 kept, "mixed".
    assert {k: v3["piece_safety"][k] for k in ("verdict", "chances", "handled", "missed")} == \
        {"verdict": "mixed", "chances": 6, "handled": 4, "missed": 2}
    week3 = cr.week_carry(db["coaching_topics"].docs, built3 + timedelta(hours=1))
    c3 = week3["carry"][0]
    assert (c3["key"], c3["weeks"]) == ("piece_safety", 3)
    # This week's own games: every chance kept, though the events since the
    # advice still include last week's misses.
    assert c3["games_showed"] == "applied" and c3["this_week"] == {"chances": 3, "handled": 3, "missed": 0}
    # The parent hears about this week's games, not the running "mixed".
    assert _parent(week3) == ["Asha has been working on this for three weeks: not moving a piece where it can be taken.",
                              "In this week's games, Asha kept the piece safe each time it came up."]
    types = _types(db)
    assert types.count("reassessed") == 2                     # each week's games judged once
    assert "resolved" not in types                            # three clean games are not "resolved"
    # The same build run again: the games are not judged twice.
    assert await cr.academy_watch(db, CHILD, now=built3 + timedelta(hours=2)) == {}
    assert _types(db).count("reassessed") == 2


@pytest.mark.asyncio
async def test_a_piece_left_attacked_is_their_threats_never_the_king():
    db = _DB()
    assert await cr.academy_report_sent(db, CHILD, "piece_left_attacked", "rep_9", now=WEEK1) \
        == ["presented", "advice_given"]
    assert [d["topic_key"] for d in db["coaching_topics"].docs] == ["opponent_threats"]
