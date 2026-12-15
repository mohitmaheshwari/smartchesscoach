"""The week's carry-over (master §33): unresolved priorities stay across
weeks, are never reset on a Monday, and the week shows its balance."""
from datetime import datetime, timedelta, timezone

import pytest

from services import coaching_relationship as cr
from tests.test_coaching_relationship_read import UID, _DB

NOW = datetime(2026, 12, 21, 9, 0, tzinfo=timezone.utc)      # a Monday


def ev(t, days_ago, **kw):
    return {"type": t, "at": NOW - timedelta(days=days_ago), "surface": "x", **kw}


def check(days_ago, new_chances, new_handled, new_missed):
    """One watch check, as watch_check writes it."""
    return ev("reassessed", days_ago, counts={"new_chances": new_chances, "new_handled": new_handled,
                                              "new_missed": new_missed})


def topic(key, events, watch=False):
    d = {"user_id": UID, "topic_key": key, "events": events}
    if watch:
        d["watch"] = {"since": events[0]["at"]}
    return d


def test_an_unresolved_fix_carries_over_and_counts_its_weeks():
    t = [topic("opponent_threats", [ev("presented", 16), ev("advice_given", 16), ev("monitoring", 16),
                               check(2, 2, 0, 2), ev("repeated", 2)], watch=True)]
    out = cr.week_carry(t, NOW)
    assert [c["key"] for c in out["carry"]] == ["opponent_threats"]
    c = out["carry"][0]
    assert c["part"] == "fix" and c["weeks"] == 3 and c["games_showed"] == "repeated"
    assert c["this_week"] == {"chances": 2, "handled": 0, "missed": 2}


def test_resolved_and_dismissed_do_not_carry():
    t = [topic("opponent_threats", [ev("advice_given", 20), ev("resolved", 1)], watch=True),
         topic("piece_safety", [ev("advice_given", 9), ev("dismissed", 3)], watch=True),
         topic("missed_tactic", [ev("presented", 2)])]          # never advised: not a priority
    assert cr.week_carry(t, NOW)["carry"] == []


def test_repeated_before_applied_and_postponed_last():
    t = [topic("piece_safety", [ev("advice_given", 30), check(1, 3, 3, 0)], watch=True),
         topic("opponent_threats", [ev("advice_given", 10), check(1, 2, 0, 2)], watch=True),
         topic("missed_tactic", [ev("advice_given", 40), ev("postponed", 1)], watch=True)]
    assert [c["key"] for c in cr.week_carry(t, NOW)["carry"]] == \
        ["opponent_threats", "piece_safety", "missed_tactic"]


def test_lessons_begun_carry_after_the_fixes_until_done_alone_or_gone_quiet():
    t = [topic("lesson:theme:fork", [ev("introduced", 12), ev("practised_with_help", 4)]),
         topic("lesson:theme:pin", [ev("introduced", 5), ev("shown_independently", 2)]),
         topic("lesson:theme:skewer", [ev("introduced", 60), ev("practised_with_help", 45)]),
         topic("opponent_threats", [ev("advice_given", 3)], watch=True)]
    out = cr.week_carry(t, NOW)
    assert [(c["key"], c["part"]) for c in out["carry"]] == \
        [("opponent_threats", "fix"), ("lesson:theme:fork", "new")]
    assert out["carry"][1]["weeks"] == 2


def test_a_manageable_number_and_the_rest_counted():
    t = [topic(f"lesson:theme:{k}", [ev("introduced", i + 1)])
         for i, k in enumerate(("fork", "pin", "skewer", "x_ray", "deflection"))]
    out = cr.week_carry(t, NOW)
    assert len(out["carry"]) == cr.WEEK_PRIORITIES and out["more"] == 2


def test_the_balance_of_the_last_seven_days():
    t = [topic("opponent_threats", [ev("advice_given", 3), ev("applied", 1)], watch=True),
         topic("lesson:theme:fork", [ev("introduced", 2), ev("practised_with_help", 2),
                                     ev("practised_with_help", 1)]),
         topic("lesson:theme:pin", [ev("recalled", 9)])]            # older than a week
    out = cr.week_carry(t, NOW)
    assert out["balance"] == {"fix": ["opponent_threats"], "new": ["lesson:theme:fork"], "retention": [],
                              "practice": ["lesson:theme:fork"], "application": ["opponent_threats"]}
    assert out["missing"] == ["retention"]


def test_monday_changes_nothing():
    t = [topic("opponent_threats", [ev("advice_given", 6), ev("repeated", 1)], watch=True)]
    sunday = cr.week_carry(t, NOW - timedelta(hours=10))["carry"]
    monday = cr.week_carry(t, NOW)["carry"]
    assert [c["key"] for c in sunday] == [c["key"] for c in monday] == ["opponent_threats"]


@pytest.mark.asyncio
async def test_the_read_writes_nothing():
    db = _DB()
    db["coaching_topics"].docs.append(topic("opponent_threats", [ev("advice_given", 6)], watch=True))
    before = [dict(d) for d in db["coaching_topics"].docs]
    out = await cr.week(db, UID, now=NOW)
    assert out["carry"][0]["key"] == "opponent_threats"
    assert db["coaching_topics"].docs == before


def test_a_second_advice_does_not_reset_the_weeks():
    t = [topic("piece_safety", [ev("advice_given", 15), ev("monitoring", 15),
                                ev("repeated", 8), ev("advice_given", 1)], watch=True)]
    assert cr.week_carry(t, NOW)["carry"][0]["weeks"] == 3


def test_this_week_is_this_weeks_own_games_summed_over_its_checks():
    t = [topic("piece_safety", [ev("advice_given", 20), check(9, 4, 0, 4),     # last week: all missed
                                ev("repeated", 9), check(5, 2, 2, 0), check(1, 1, 1, 0),
                                ev("repeated", 1)], watch=True)]           # cumulative events still say repeated
    c = cr.week_carry(t, NOW)["carry"][0]
    assert c["this_week"] == {"chances": 3, "handled": 3, "missed": 0}
    assert c["games_showed"] == "applied"


def test_no_check_this_week_is_not_no_chance():
    t = [topic("piece_safety", [ev("advice_given", 20), check(10, 2, 1, 1)], watch=True)]
    c = cr.week_carry(t, NOW)["carry"][0]
    assert c["this_week"] is None and c["games_showed"] is None
    t = [topic("piece_safety", [ev("advice_given", 20), check(2, 0, 0, 0)], watch=True)]
    assert cr.week_carry(t, NOW)["carry"][0]["games_showed"] == "no_chance"


def test_a_topic_that_cannot_be_counted_says_so_never_nought_of_nought():
    from services import coaching_objective as co

    t = [topic("king_safety", [ev("advice_given", 10), check(1, 0, 0, 0)], watch=True),
         topic("opponent_threats", [ev("advice_given", 10), check(1, 2, 1, 1)], watch=True)]
    by_key = {c["key"]: c for c in cr.week_carry(t, NOW)["carry"]}
    assert by_key["king_safety"]["countable"] is False
    assert by_key["king_safety"]["this_week"] is None and by_key["king_safety"]["games_showed"] is None
    assert by_key["opponent_threats"]["countable"] is True
    assert by_key["opponent_threats"]["this_week"] == {"chances": 2, "handled": 1, "missed": 1}
    assert co.objective_title("opponent_threats") == "Answering their threats"
    assert co.objective_title("king_safety") == "Answering threats to your king"
