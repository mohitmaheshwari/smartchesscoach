"""Deleting an account takes the coaching evidence with it.

services/account_deletion.py. The sweep walks every collection and deletes by
`user_id`, which is what makes a newly added store safe by default -- but only
while that store carries the field. The newest evidence in the coaching story
lives in four places (services/watch_answers.py and
services/practice_assistance.py read and write them), and a student who asks
to be deleted should not leave behind which moves he tried at a Watch stop or
where he needed the answer put on screen.

`tests/test_account_recovery_and_deletion.py` covers the same promise through
the HTTP endpoint, but it imports `mongomock_motor`, which is neither
installed nor in `requirements.txt`, so it does not run here. This tests the
sweep itself and needs nothing but a dict.
"""
import asyncio
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services import account_deletion as ad  # noqa: E402

MINE, THEIRS = "u1", "u2"

# Where the coaching story's evidence about one student is kept.
EVIDENCE = ("watch_answers", "watch_sessions", "puzzle_attempts", "puzzle_reveals",
            "landing_checks", "learning_sessions", "reflection_sessions",
            "player_accepted_causes", "reply_check_responses", "line_board_events",
            "plan_activity", "user_active_focus", "player_coach_files")


class Coll:
    def __init__(self, rows=()):
        self.rows = [dict(r) for r in rows]

    def find(self, query=None, _projection=None):
        rows = [r for r in self.rows if all(r.get(k) == v for k, v in (query or {}).items())]

        class _Cursor:
            async def to_list(self, _n=None):
                return rows

        return _Cursor()

    async def delete_many(self, query):
        def hit(row):
            for key, want in query.items():
                if isinstance(want, dict) and "$in" in want:
                    if row.get(key) not in want["$in"]:
                        return False
                elif row.get(key) != want:
                    return False
            return True

        self.rows = [r for r in self.rows if not hit(r)]

    async def delete_one(self, query):
        await self.delete_many(query)

    async def update_one(self, _query, _update):
        return None


class DB:
    def __init__(self, names):
        self._c = {name: Coll([{"user_id": MINE, "ply": 30}, {"user_id": THEIRS, "ply": 44}])
                   for name in names}
        self._c["users"] = Coll([{"user_id": MINE}, {"user_id": THEIRS}])
        self._c["games"] = Coll([{"user_id": MINE, "game_id": "g1"},
                                 {"user_id": THEIRS, "game_id": "g2"}])

    def __getitem__(self, name):
        return self._c.setdefault(name, Coll())

    def __getattr__(self, name):
        return self[name]

    async def list_collection_names(self):
        return list(self._c)

    def left(self, name):
        return [r["user_id"] for r in self._c[name].rows]


@pytest.mark.parametrize("name", EVIDENCE)
def test_one_students_evidence_goes_and_the_others_stays(name):
    db = DB(EVIDENCE)
    asyncio.run(ad.delete_user_rows(db, MINE))
    assert db.left(name) == [THEIRS], name


def test_the_account_itself_goes_last_and_only_his():
    db = DB(EVIDENCE)
    asyncio.run(ad.delete_user_rows(db, MINE))
    assert db.left("users") == [THEIRS]


def test_a_collection_the_sweep_cannot_touch_does_not_save_the_rest():
    """A view or a capped collection must not leave the other rows behind."""
    db = DB(EVIDENCE)

    class Awkward(Coll):
        async def delete_many(self, _query):
            raise RuntimeError("cannot delete from a view")

    db._c["watch_answers"] = Awkward([{"user_id": MINE}])
    asyncio.run(ad.delete_user_rows(db, MINE))
    assert db.left("puzzle_attempts") == [THEIRS]
    assert db.left("users") == [THEIRS]
