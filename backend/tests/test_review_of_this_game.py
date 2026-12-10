"""The link to "this game" can only ever be the student's own game.

`_review_of_this_game` answers the question "has the row for this finished
coach game been written yet, and where is it?". It is asked with a session id
that arrives in the URL, so the lookup is keyed on the student as well: a
session id belonging to somebody else must find nothing, not their game.
"""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import routes.coach_play as play  # noqa: E402


class _Games:
    """The one call this helper makes, with the filter it made it with."""

    def __init__(self, rows):
        self.rows = rows
        self.asked = None

    async def find_one(self, where, fields=None):
        self.asked = where
        return next(
            (row for row in self.rows
             if all(row.get(key) == value for key, value in where.items())),
            None,
        )


class _Db:
    def __init__(self, rows):
        self.games = _Games(rows)


def _ask(rows, user_id="u1", session_id="s1"):
    db_was = play.db
    play.db = _Db(rows)
    try:
        return (asyncio.run(play._review_of_this_game(user_id, session_id)),
                play.db.games.asked)
    finally:
        play.db = db_was


HIS = {"user_id": "u1", "coach_session_id": "s1", "game_id": "coach_s1"}


def test_his_own_finished_game_is_where_the_review_is():
    where, asked = _ask([HIS])
    assert where == "/game/coach_s1"
    assert asked == {"user_id": "u1", "coach_session_id": "s1"}


def test_another_student_s_game_is_not_found_by_its_session_id():
    other = dict(HIS, user_id="u2")
    assert _ask([other])[0] is None


def test_nothing_is_offered_while_the_row_is_not_written():
    assert _ask([])[0] is None


def test_nothing_is_offered_without_a_student_or_a_session():
    assert _ask([HIS], user_id="")[0] is None
    assert _ask([HIS], session_id="")[0] is None


def test_a_read_that_fails_costs_the_link_and_nothing_else():
    class _Broken(_Games):
        async def find_one(self, where, fields=None):
            raise RuntimeError("mongo is away")

    db_was = play.db
    play.db = type("D", (), {"games": _Broken([])})()
    try:
        assert asyncio.run(play._review_of_this_game("u1", "s1")) is None
    finally:
        play.db = db_was
