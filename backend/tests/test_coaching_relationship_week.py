"""The week's carry-over (master §33): unresolved priorities stay across
weeks, are never reset on a Monday, and the week shows its balance."""
from datetime import datetime, timedelta, timezone

import pytest

from services import coaching_relationship as cr
from tests.test_coaching_relationship_read import UID, _DB

NOW = datetime(2026, 12, 21, 9, 0, tzinfo=timezone.utc)      # a Monday


def ev(t, days_ago, **kw):
    return {"type": t, "at": NOW - timedelta(days=days_ago), "surface": "x", **kw}


def topic(key, events, watch=False):
    d = {"user_id": UID, "topic_key": key, "events": events}
    if watch:
        d["watch"] = {"since": events[0]["at"]}
    return d


def test_an_unresolved_fix_carries_over_and_counts_its_weeks():
    t = [topic("king_safety", [ev("presented", 16), ev("advice_given", 16), ev("monitoring", 16),
                               ev("reassessed", 2), ev("repeated", 2)], watch=True)]
    out = cr.week_carry(t, NOW)
    assert [c["key"] for c in out["carry"]] == ["king_safety"]
    c = out["carry"][0]
    assert c["part"] == "fix" and c["weeks"] == 3 and c["games_showed"] == "repeated"


def test_resolved_and_dismissed_do_not_carry():
    t = [topic("king_safety", [ev("advice_given", 20), ev("resolved", 1)], watch=True),
         topic("piece_safety", [ev("advice_given", 9), ev("dismissed", 3)], watch=True),
         topic("missed_tactic", [ev("presented", 2)])]          # never advised: not a priority
    assert cr.week_carry(t, NOW)["carry"] == []


def test_repeated_before_improving_and_postponed_last():
    t = [topic("piece_safety", [ev("advice_given", 30), ev("improving", 1)], watch=True),
         topic("king_safety", [ev("advice_given", 10), ev("repeated", 1)], watch=True),
         topic("missed_tactic", [ev("advice_given", 40), ev("postponed", 1)], watch=True)]
    assert [c["key"] for c in cr.week_carry(t, NOW)["carry"]] == \
        ["king_safety", "piece_safety", "missed_tactic"]


def test_lessons_begun_carry_after_the_fixes_until_done_alone_or_gone_quiet():
    t = [topic("lesson:theme:fork", [ev("introduced", 12), ev("practised_with_help", 4)]),
         topic("lesson:theme:pin", [ev("introduced", 5), ev("shown_independently", 2)]),
         topic("lesson:theme:skewer", [ev("introduced", 60), ev("practised_with_help", 45)]),
         topic("king_safety", [ev("advice_given", 3)], watch=True)]
    out = cr.week_carry(t, NOW)
    assert [(c["key"], c["part"]) for c in out["carry"]] == \
        [("king_safety", "fix"), ("lesson:theme:fork", "new")]
    assert out["carry"][1]["weeks"] == 2


def test_a_manageable_number_and_the_rest_counted():
    t = [topic(f"lesson:theme:{k}", [ev("introduced", i + 1)])
         for i, k in enumerate(("fork", "pin", "skewer", "x_ray", "deflection"))]
    out = cr.week_carry(t, NOW)
    assert len(out["carry"]) == cr.WEEK_PRIORITIES and out["more"] == 2


def test_the_balance_of_the_last_seven_days():
    t = [topic("king_safety", [ev("advice_given", 3), ev("applied", 1)], watch=True),
         topic("lesson:theme:fork", [ev("introduced", 2), ev("practised_with_help", 2),
                                     ev("practised_with_help", 1)]),
         topic("lesson:theme:pin", [ev("recalled", 9)])]            # older than a week
    out = cr.week_carry(t, NOW)
    assert out["balance"] == {"fix": ["king_safety"], "new": ["lesson:theme:fork"], "retention": [],
                              "practice": ["lesson:theme:fork"], "application": ["king_safety"]}
    assert out["missing"] == ["retention"]


def test_monday_changes_nothing():
    t = [topic("king_safety", [ev("advice_given", 6), ev("repeated", 1)], watch=True)]
    sunday = cr.week_carry(t, NOW - timedelta(hours=10))["carry"]
    monday = cr.week_carry(t, NOW)["carry"]
    assert [c["key"] for c in sunday] == [c["key"] for c in monday] == ["king_safety"]


@pytest.mark.asyncio
async def test_the_read_writes_nothing():
    db = _DB()
    db["coaching_topics"].docs.append(topic("king_safety", [ev("advice_given", 6)], watch=True))
    before = [dict(d) for d in db["coaching_topics"].docs]
    out = await cr.week(db, UID, now=NOW)
    assert out["carry"][0]["key"] == "king_safety"
    assert db["coaching_topics"].docs == before
