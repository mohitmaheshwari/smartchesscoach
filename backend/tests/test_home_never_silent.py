"""Home is never silent (coordinator, 14 Dec).

The tester's Home 3 had no coach message at all: the coach-memory read picked
a move from a game with the coach, the talk could not find that move, and
talk() returned nothing, so not even the day line was said. Now a move the
page cannot show falls back to the day line, and the day line falls back to
the next step today has.
"""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services import coaching_relationship as cr  # noqa: E402
from services import home_two_student as h2  # noqa: E402
from services import progress_two as p2  # noqa: E402

FIX = {"slot": "fix", "title": "Find the better move in one of your games.", "url": "/game/g1?move=24"}
NEW = {"slot": "new", "title": "Fork", "url": "/training/theme/theme-fork?from=today"}
LOOK = {"slot": "look_back", "title": "Pins", "url": "/training/theme/theme-pin?from=today"}


class _Db:
    class _Rows:
        def find(self, *_a, **_k):
            class _C:
                def sort(self, *_a, **_k):
                    return self

                async def to_list(self, length=None):
                    return []
            return _C()

        async def find_one(self, *_a, **_k):
            return None

    def __init__(self):
        self.reflection_sessions = self._Rows()
        self.coaching_topics = self._Rows()

    def __getitem__(self, name):
        return getattr(self, name)


def _talk(nxt, with_day=True):
    async def _next(*_a, **_k):
        return nxt

    async def _none(*_a, **_k):
        return []

    was_next, was_read = cr.next_conversation, p2.read_moments
    cr.next_conversation, p2.read_moments = _next, _none
    try:
        return asyncio.run(h2.talk(_Db(), "u1", with_day=with_day))
    finally:
        cr.next_conversation, p2.read_moments = was_next, was_read


def test_a_picked_move_the_page_cannot_find_falls_back_to_the_day():
    for pick in ("follow_up_repeated", "teaching_moment", "objective_moment", "unfinished"):
        got = _talk({"pick": pick, "moment": {"game_id": "coach1", "ply": 12},
                     "topic": {"key": "piece_safety"}})
        assert got == {"day": True, "pick": "look_back", "topic_key": "piece_safety", "evidence": {}}, pick


def test_a_follow_up_that_went_well_falls_back_too():
    got = _talk({"pick": "follow_up_applied", "moment": {"game_id": "coach1", "ply": 8},
                 "also": {"game_id": "coach1", "ply": 20}, "topic": {"key": "piece_safety"}})
    assert got["day"] and got["pick"] == "look_back"


def test_a_day_pick_is_kept_as_it_was():
    got = _talk({"pick": "teach_new", "moment": None, "topic": None})
    assert got["pick"] == "teach_new"


def test_home_two_without_a_day_card_still_gets_nothing_made_up():
    assert _talk({"pick": "follow_up_repeated", "moment": {"game_id": "coach1", "ply": 12}},
                 with_day=False) is None


def _said(talk):
    return talk["turns"][0]["lines"][0]


def test_the_day_line_uses_the_pick_when_today_has_its_step():
    got = h2.day_talk({"pick": "look_back"}, [FIX, NEW, LOOK])
    assert _said(got) == "Today, let us look back at Pins, to check it has stuck."


def test_no_look_back_today_means_something_new():
    got = h2.day_talk({"pick": "look_back"}, [FIX, NEW])
    assert _said(got) == "Today I would like to show you something new: Fork."
    assert got["pick"] == "teach_new" and got["slot"] == "new"


def test_only_a_fix_today_names_the_fix():
    got = h2.day_talk({"pick": "look_back", "topic_key": "piece_safety"}, [FIX])
    assert _said(got) == "Today, let us start here: find the better move in one of your games."
    assert got["turns"][1]["choices"][0]["href"] == FIX["url"]
    assert got["slot"] == "fix"
    # Home 3 shows the step as its own card, so no second Start button there.
    assert len(h2.day_talk({"pick": "look_back"}, [FIX], with_button=False)["turns"]) == 1


def test_no_step_at_all_is_still_nothing_made_up():
    assert h2.day_talk({"pick": "look_back"}, []) is None


def test_the_strip_keeps_this_weeks_step_when_the_line_only_points_at_the_fix():
    from services import home_three as h3

    today = {"activities": [dict(FIX, lead=True)], "working_on": "leaving a piece where it can be taken"}
    talk = h2.day_talk({"pick": "look_back"}, today["activities"], with_button=False)
    assert h3.lesson_of_the_day(talk, today) == "leaving a piece where it can be taken"


def test_a_new_idea_today_does_not_move_the_strip_off_this_weeks_step():
    """Tester, 14 Dec: "working on Checkmate in one" above a plan saying
    "Leaving a piece where it can be taken"."""
    from services import home_three as h3

    mate = {"slot": "new", "title": "Checkmate in one", "url": "/training/theme/theme-mateIn1", "lead": True}
    today = {"activities": [dict(FIX), mate], "working_on": "leaving a piece where it can be taken"}
    for pick in ("teach_new", "look_back"):
        talk = h2.day_talk({"pick": pick}, today["activities"], with_button=False)
        assert h3.lesson_of_the_day(talk, today) == "leaving a piece where it can be taken", pick
    # With no week step, the day's step still names something.
    talk = h2.day_talk({"pick": "teach_new"}, today["activities"], with_button=False)
    assert h3.lesson_of_the_day(talk, {"activities": today["activities"]}) == "Checkmate in one"
