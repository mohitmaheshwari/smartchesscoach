"""The Home dashboard (HOME_AND_MY_COACH scope, piece 5): Home 3's answer
under its own surface, no talk shown or recorded as presented, plus the
clock line and the watchlist. Behind the page-2 gate."""
import asyncio
import os
import sys
import types
from datetime import datetime, timedelta, timezone

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from fastapi import HTTPException  # noqa: E402

from routes import home_dashboard as route  # noqa: E402
from routes.page_two import PAGE_TWO_SURFACES, require_page_two  # noqa: E402
from services import home_dashboard as hd  # noqa: E402
from services import home_three as h3  # noqa: E402
from services import play_advice as pa  # noqa: E402

NOW = datetime(2026, 12, 14, 12, 0, tzinfo=timezone.utc)


def _request(view_as=None):
    return types.SimpleNamespace(state=types.SimpleNamespace(view_as=view_as))


# ---------------------------------------------------------------- the route
def test_a_page_two_surface_behind_the_gate():
    assert "home_dashboard" in PAGE_TWO_SURFACES
    r = next(r for r in route.router.routes if r.path == "/home-dashboard")
    assert require_page_two in [d.call for d in r.dependant.dependencies]


def test_an_account_outside_the_gate_gets_404(monkeypatch):
    monkeypatch.setenv("PAGE_TWO_EMAILS", "someone@example.com")
    out = types.SimpleNamespace(email="other@example.com", user_id="u", role="user")
    with pytest.raises(HTTPException) as err:
        asyncio.run(require_page_two(out))
    assert err.value.status_code == 404


def test_viewing_as_someone_stores_nothing(monkeypatch):
    seen = {}

    async def page(db, user, tz, store=True):
        seen.update(user=user, tz=tz, store=store)
        return {}

    monkeypatch.setattr(route.home_dashboard, "page", page)
    user = types.SimpleNamespace(user_id="u1")
    asyncio.run(route.get_page(_request(), tz="Asia/Kolkata", user=user))
    assert seen == {"user": {"user_id": "u1"}, "tz": "Asia/Kolkata", "store": True}
    asyncio.run(route.get_page(_request(view_as="u2"), tz=None, user=user))
    assert seen["store"] is False


# ------------------------------------------------------- the page's answer
def test_home_three_under_its_own_surface_without_the_talk(monkeypatch):
    seen = {}

    async def page(db, user, tz, store=True, surface="home_3", present_talk=True):
        seen.update(store=store, surface=surface, present_talk=present_talk)
        return {"today": {"state": "ready"}, "conversation": {"text": "a talk"}}

    async def nothing(*a, **k):
        return None

    async def none_watched(*a, **k):
        return []

    monkeypatch.setattr(hd.home_three, "page", page)
    monkeypatch.setattr(hd, "clock_line", nothing)
    monkeypatch.setattr(hd, "watchlist", none_watched)
    monkeypatch.setattr(hd, "_lead", nothing)
    out = asyncio.run(hd.page(None, {"user_id": "u1"}, "Asia/Kolkata"))
    assert seen == {"store": True, "surface": "home_dashboard", "present_talk": False}
    assert "conversation" not in out
    assert out["clock_advice"] is None and out["watchlist"] == []
    assert out["coach"] is None


# ------------------------------------------------- the coach's reading (22 Dec)
def test_lead_is_read_without_moving_it(monkeypatch):
    from services import coaching_objective as co

    seen = {}

    async def lead_objective(db, user_id, **kw):
        seen.update(kw)
        return {"title": "Keeping your pieces safe"}

    monkeypatch.setattr(co, "lead_objective", lead_objective)
    assert asyncio.run(hd._lead(None, "u1"))["title"] == "Keeping your pieces safe"
    assert seen.get("write") in (None, False)


def test_lead_unread_is_none_not_an_error(monkeypatch):
    from services import coaching_objective as co

    async def broken(*a, **k):
        raise RuntimeError("down")

    monkeypatch.setattr(co, "lead_objective", broken)
    assert asyncio.run(hd._lead(None, "u1")) is None


def test_headline_says_an_activity_title_as_what_we_work_on():
    assert hd.headline_of("Keeping your pieces safe") == "Let’s work on keeping your pieces safe."
    assert hd.headline_of("Calculate before you commit") == "Calculate before you commit."


def test_what_he_said_explains_the_practice():
    from services.coaching_objective import METHOD_REASONS

    lead = {"topic_key": "piece_safety", "title": "Keeping your pieces safe", "status": "seen",
            "what_to_do": "Before you move, check which of your pieces are not protected",
            "activity": {"kind": "develop", "method": "miscalculated"}}
    out = hd.coach_reading(lead, [])
    assert out["headline"] == "Let’s work on keeping your pieces safe."
    assert out["body"] == METHOD_REASONS["miscalculated"]
    assert out["focus"] == {"title": "Keeping your pieces safe", "status": "Working on it",
                            "line": "Before you move, check which of your pieces are not protected."}


def test_without_what_he_said_the_coach_says_what_to_do():
    lead = {"topic_key": "king_safety", "title": "Answering threats to your king",
            "what_to_do": "Look for the check or capture coming at your king first.", "status": "suspected"}
    out = hd.coach_reading(lead, [])
    assert out["body"] == "Look for the check or capture coming at your king first."
    # Not said twice on one page.
    assert out["focus"] == {"title": "Answering threats to your king", "status": "Checking", "line": None}


def test_focus_shows_what_this_weeks_games_showed_for_the_same_topic():
    lead = {"topic_key": "piece_safety", "title": "Keeping your pieces safe", "what_to_do": "x"}
    watched = [{"key": "king_safety", "line": "other"},
               {"key": "piece_safety", "line": hd.WATCH_WORDS["applied"], "shows": "applied"}]
    assert hd.coach_reading(lead, watched)["focus"]["line"] == hd.WATCH_WORDS["applied"]


def test_no_lead_no_reading():
    assert hd.coach_reading(None) is None
    assert hd.coach_reading({"title": "  "}) is None


class _Users:
    async def find_one(self, *a, **k):
        return {}


def test_present_talk_false_records_the_visit_but_not_the_talk(monkeypatch):
    """home_three.page itself: the dashboard's visit is recorded, the talk it
    does not show is never recorded as presented."""
    from routes import home as home_routes
    from services import coaching_relationship as cr
    from services import home_two_student
    from services import player_coach_file as pcf

    calls = []

    async def talk(*a, **k):
        return {"lesson": "Look before you take", "text": "a move talk"}

    async def coach_file_for(uid):
        return {"state": "building"}

    async def day(*a, **k):
        return {"state": "ready", "activities": [{"slot": "fix", "title": "t"}]}

    async def record_visit(db, uid, surface):
        calls.append(("visit", surface))

    async def home_presented(db, uid, conversation, surface):
        calls.append(("presented", surface))

    async def none(*a, **k):
        return None

    monkeypatch.setattr(home_two_student, "talk", talk)
    monkeypatch.setattr(home_routes, "coach_file_for", coach_file_for)
    monkeypatch.setattr(h3, "day", day)
    monkeypatch.setattr(h3, "last_visit_day", none)
    monkeypatch.setattr(h3, "week_line", none)
    monkeypatch.setattr(pcf, "record_visit", record_visit)
    monkeypatch.setattr(cr, "home_presented", home_presented)
    db = types.SimpleNamespace(users=_Users())

    asyncio.run(h3.page(db, {"user_id": "u1"}, None, surface="home_dashboard", present_talk=False))
    assert calls == [("visit", "home_dashboard")]
    calls.clear()
    asyncio.run(h3.page(db, {"user_id": "u1"}, None, surface="home_3"))
    assert calls == [("visit", "home_3"), ("presented", "home_3")]


# ---------------------------------------------- before your next game
ADVICE = {"clocks": ["3+2"], "instead": "5+3",
          "headline": "Your 3+2 games go badly, mostly on the clock.",
          "detail": "Your 5+3 games go better. Play 5+3 instead.", "measured": {}}


def _game(i, base, inc):
    return {"game_id": f"g{i}", "result": "1-0", "user_color": "white",
            "pgn": f'[TimeControl "{base}+{inc}"]\n\n1. e4 1-0',
            "played_at_utc": NOW - timedelta(days=i)}


def _recent(games, skipped=()):
    return hd.recent_clocks(pa.clock_rows(games, list(skipped)))


def test_a_clock_they_still_play_gets_home_ones_words():
    recent = _recent([_game(i, 180, 2) for i in range(10)])
    assert recent == {"3+2"}
    assert hd.clock_for_now(ADVICE, recent) == {"headline": ADVICE["headline"], "detail": ADVICE["detail"]}


def test_a_clock_they_have_left_says_nothing():
    games = [_game(i, 300, 3) for i in range(10)] + [_game(i, 180, 2) for i in range(10, 30)]
    assert hd.clock_for_now(ADVICE, _recent(games)) is None


def test_only_the_newest_ten_count():
    games = [_game(i, 300, 3) for i in range(9)] + [_game(9, 180, 2)] + [_game(10, 60, 0)]
    assert _recent(games) == {"5+3", "3+2"}


def test_skipped_games_count_as_games_they_play():
    skipped = [{"base_seconds": 180, "increment_seconds": 2, "result": "loss", "ending": "time",
                "rated": True, "played_at_utc": NOW - timedelta(hours=1)}]
    assert "3+2" in _recent([_game(i, 300, 3) for i in range(1, 10)], skipped)


def test_no_advice_no_line():
    assert hd.clock_for_now(None, {"3+2"}) is None
    assert hd.clock_for_now({"headline": ""}, {"3+2"}) is None


# --------------------------------------------------------- the watchlist
def _item(key, showed, chances=0, part="fix", postponed=False):
    week = None if showed is None else {"chances": chances, "handled": 0, "missed": 0}
    return {"key": key, "part": part, "games_showed": showed, "this_week": week,
            "weeks": 1, "postponed": postponed}


def test_words_follow_this_weeks_games_and_never_overclaim():
    assert hd.watch_words(_item("k", "applied", 3), "applied") == hd.WATCH_WORDS["applied"]
    assert hd.watch_words(_item("k", "repeated", 2), "repeated") == hd.WATCH_WORDS["repeated"]
    # Kept, but below the week line's rules: not "going better".
    assert hd.watch_words(_item("k", "applied", 1), None) == hd.WATCH_WORDS["too_early"]
    assert hd.watch_words(_item("k", "repeated", 1), None) == hd.WATCH_WORDS["too_early"]
    assert hd.watch_words(_item("k", "mixed", 2), None) == hd.WATCH_WORDS["mixed"]
    assert hd.watch_words(_item("k", "no_chance"), None) == hd.WATCH_WORDS["no_chance"]
    assert hd.watch_words(_item("k", None), None) == hd.WATCH_WORDS[None]
    for line in hd.WATCH_WORDS.values():
        assert not any(ch.isdigit() for ch in line)


def test_watchlist_is_game_topics_only_in_memorys_order(monkeypatch):
    from services import coaching_relationship as cr

    carry = [_item("piece_safety", "applied", 3), _item("lesson:fork", None, part="new"),
             _item("king_safety", "no_chance", postponed=True), _item("missed_tactic", "mixed", 2),
             _item("no_such_topic", None)]

    async def read_topics(db, uid):
        return []

    async def verdict(db, uid, item, topics, now):
        return "applied" if item["key"] == "piece_safety" else None

    monkeypatch.setattr(cr, "read_topics", read_topics)
    monkeypatch.setattr(cr, "week_carry", lambda topics, now: {"carry": carry})
    monkeypatch.setattr(hd.home_three, "carry_verdict", verdict)
    monkeypatch.setattr(hd.home_three, "carry_title",
                        lambda k: {"piece_safety": "Keeping your pieces safe",
                                   "missed_tactic": "Seeing tactics"}.get(k))
    out = asyncio.run(hd.watchlist(None, "u1", NOW))
    assert out == [
        {"key": "piece_safety", "title": "Keeping your pieces safe", "line": hd.WATCH_WORDS["applied"],
         "shows": "applied"},
        {"key": "missed_tactic", "title": "Seeing tactics", "line": hd.WATCH_WORDS["mixed"],
         "shows": None},
    ]


def test_watchlist_unread_is_empty_not_an_error(monkeypatch):
    from services import coaching_relationship as cr

    async def broken(db, uid):
        raise RuntimeError("down")

    monkeypatch.setattr(cr, "read_topics", broken)
    assert asyncio.run(hd.watchlist(None, "u1", NOW)) == []
