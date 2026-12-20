"""A game is not "analyzed" to the page until its move rows exist.

The worker marks a game read before it writes the move rows the review reads;
they came 2.5 to 10 s later on ten local connects (2026-12-18). A student who
tapped "Show me what you found" at once got a review with nothing in it, just
after the waiting page had shown them the moment.
"""
import asyncio
import os
import sys
import unittest
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from routes import games as route  # noqa: E402
from routes.auth import User  # noqa: E402

CARD = {"item_id": "fd_1", "san": "Na5"}
STUDENT = User(user_id="u1", name="Student")


class _One:
    def __init__(self, doc):
        self.doc = doc

    async def find_one(self, *a, **k):
        return self.doc


class _Db:
    def __init__(self, game, rows=False, queue=None):
        self.games = _One(game)
        self.move_observations = _One({"_id": 1} if rows else None)
        self.analysis_queue = _One(queue)


def _status(db):
    route.set_db(db)
    return asyncio.run(route.get_game_analysis_status("g1", STUDENT))


def _read(seconds_ago):
    # naive UTC, as pymongo returns it
    return datetime.utcnow() - timedelta(seconds=seconds_ago)


class ReadyWaitsForTheMoveRows(unittest.TestCase):
    def test_read_just_now_without_rows_is_still_being_read(self):
        out = _status(_Db({"is_analyzed": True, "analyzed_at": _read(3), "first_moment": CARD},
                          queue={"status": "completed", "retry_count": 1}))
        self.assertEqual(out["status"], "processing")
        # the card stays on the page, and nothing says it is trying again
        self.assertEqual(out["first_moment"], CARD)
        self.assertNotIn("retry_count", out)

    def test_with_its_rows_it_is_analyzed(self):
        out = _status(_Db({"is_analyzed": True, "analyzed_at": _read(3)}, rows=True))
        self.assertEqual(out, {"status": "analyzed"})

    def test_rows_that_never_come_do_not_hold_the_page_forever(self):
        out = _status(_Db({"is_analyzed": True,
                           "analyzed_at": _read(route.MOVE_ROWS_GRACE_SECONDS + 5)}))
        self.assertEqual(out, {"status": "analyzed"})

    def test_a_game_with_no_read_time_is_analyzed_as_before(self):
        self.assertEqual(_status(_Db({"is_analyzed": True})), {"status": "analyzed"})

    def test_a_game_not_read_yet_is_unchanged(self):
        out = _status(_Db({"is_analyzed": False, "first_moment": CARD},
                          queue={"status": "processing"}))
        self.assertEqual(out["status"], "processing")
        self.assertEqual(out["first_moment"], CARD)


if __name__ == "__main__":
    unittest.main()
