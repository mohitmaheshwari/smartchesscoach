"""The parent report's "Week by week" line, from coach memory's week carry.

Approved wording (coordinator, 14 Dec). Only this week's own games count, and
"kept it safe each time" needs IMPROVING_MIN_CHANCES chances. No digit.
"""
import re

from services import academy_service as svc
from services.coaching_relationship import IMPROVING_MIN_CHANCES


def _item(weeks=2, this_week=None, key="piece_safety", **more):
    return {"key": key, "part": "fix", "weeks": weeks, "this_week": this_week, **more}


def _says(item):
    section = svc.carry_section("Asha", item)
    return None if section is None else [section["headline"], *section["lines"]]


def _week(chances, handled, missed):
    return {"chances": chances, "handled": handled, "missed": missed}


def test_the_weeks_are_words():
    assert _says(_item(weeks=1))[0] == \
        "Asha started working on this this week: not moving a piece where it can be taken."
    assert _says(_item(weeks=4))[0] == \
        "Asha has been working on this for four weeks: not moving a piece where it can be taken."
    assert "many weeks" in _says(_item(weeks=40))[0]


def test_each_week_case():
    floor = IMPROVING_MIN_CHANCES
    cases = {
        "applied": (_week(floor, floor, 0), "In this week's games, Asha kept the piece safe each time it came up."),
        "too few": (_week(floor - 1, floor - 1, 0), "This week's games did not test it enough to say yet."),
        "mixed": (_week(3, 1, 2), "In this week's games, Asha kept it safe some of the time, not every time."),
        "repeated": (_week(1, 0, 1),
                     "In this week's games, it still happened each time it came up. We will keep working on it."),
        "no chance": (_week(0, 0, 0), "This week's games did not test it, so there is nothing new to say yet."),
        "no games read": (None, "No games were read this week. We will look again next week."),
    }
    for name, (week, line) in cases.items():
        assert _says(_item(this_week=week))[1] == line, name


def test_nothing_to_carry():
    assert svc.carry_section("Asha", None) is None
    assert svc.carry_section("Asha", _item(key="king_safety")) is None       # only piece_left_takeable
    assert svc.carry_section("Asha", _item(postponed=True)) is None


def test_no_digit_in_the_report():
    week = {"games": {"count": 3, "days": 3, "analysed": 3, "wins": 1, "losses": 2}}
    for this_week in (None, _week(0, 0, 0), _week(5, 5, 0), _week(2, 2, 0), _week(4, 1, 3), _week(2, 0, 2)):
        for weeks in (1, 2, 9, 12):
            out = svc.render_report(week, child_name="Asha", carry=_item(weeks=weeks, this_week=this_week))
            carry = [s for s in out["sections"] if s["kind"] == "carry"]
            assert len(carry) == 1
            text = " ".join([carry[0]["eyebrow"], carry[0]["headline"], *carry[0]["lines"]])
            assert not re.search(r"\d", text), text


def test_the_report_without_carry_is_unchanged():
    week = {"games": {"count": 3, "days": 3, "analysed": 3}}
    assert svc.render_report(week, child_name="Asha") == svc.render_report(week, child_name="Asha", carry=None)
    assert all(s["kind"] != "carry" for s in svc.render_report(week, child_name="Asha")["sections"])


def test_never_both_it_happened_and_kept_safe():
    """The report's habit section ("it happened in more than one game this
    week") and coach memory count different things; the page must not say
    both that and "kept it safe each time"."""
    floor = IMPROVING_MIN_CHANCES
    keeps = {"mixed": _week(3, 1, 2), "repeated": _week(2, 0, 2)}
    drops = {"applied": _week(floor, floor, 0), "too few": _week(1, 1, 0),
             "no chance": _week(0, 0, 0), "no games read": None}
    for name, week in keeps.items():
        assert len(svc.carry_section("Asha", _item(this_week=week), habit_shown=True)["lines"]) == 1, name
    for name, week in drops.items():
        section = svc.carry_section("Asha", _item(this_week=week), habit_shown=True)
        assert section["lines"] == [] and "two weeks" in section["headline"], name


def test_render_report_knows_when_the_habit_is_shown():
    from tests.test_academy_service import _full_week
    shown = _full_week()
    assert shown["habit"]["id"] in svc.HABIT_WORDS
    applied = _item(this_week=_week(5, 5, 0))
    out = svc.render_report(shown, child_name="Asha", carry=applied)
    assert next(s for s in out["sections"] if s["kind"] == "carry")["lines"] == []
    out = svc.render_report({**shown, "habit": None}, child_name="Asha", carry=applied)
    assert next(s for s in out["sections"] if s["kind"] == "carry")["lines"] == \
        ["In this week's games, Asha kept the piece safe each time it came up."]


def test_no_games_read_is_not_said_when_the_report_read_games():
    assert svc.carry_section("Asha", _item(), games_read=True)["lines"] == []
    out = svc.render_report({"games": {"count": 0}}, child_name="Asha", carry=_item())
    assert next(x for x in out["sections"] if x["kind"] == "carry")["lines"] == \
        ["No games were read this week. We will look again next week."]
    out = svc.render_report({"games": {"count": 3, "days": 2, "analysed": 3}}, child_name="Asha", carry=_item())
    assert next(x for x in out["sections"] if x["kind"] == "carry")["lines"] == []


def test_a_piece_left_attacked_has_its_own_words():
    says = _says(_item(key="opponent_threats", weeks=3, this_week=_week(1, 0, 1)))
    assert says == ["Asha has been working on this for three weeks: not leaving a piece where it is attacked.",
                    "In this week's games, it still happened each time it came up. We will keep working on it."]
    assert svc.carry_section("Asha", _item(key="king_safety")) is None


def test_the_report_carries_the_habit_it_names_this_week(monkeypatch):
    """routes/academy._carry_for: this week's habit's topic first, else the
    first carried habit the report has words for."""
    import asyncio
    from routes import academy as route
    from services import coaching_relationship as cr

    carry = [{"key": "king_safety"}, {"key": "piece_safety"}, {"key": "opponent_threats"}]

    async def week(db, user_id, now=None):
        return {"carry": carry}
    monkeypatch.setattr(cr, "week", week)
    student = {"child_user_id": "c1"}
    pick = lambda row: asyncio.run(route._carry_for(student, row))
    assert pick({"habit": {"id": "piece_left_attacked"}})["key"] == "opponent_threats"
    assert pick({"habit": {"id": "piece_left_takeable"}})["key"] == "piece_safety"
    assert pick({"habit": None})["key"] == "piece_safety"
    assert pick(None)["key"] == "piece_safety"
    assert asyncio.run(route._carry_for({}, None)) is None
