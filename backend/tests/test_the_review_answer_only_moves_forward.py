"""Where is my review? The answer may never go backwards.

Measured on Mohit's own game oywlkXd3, which ended 2026-12-23 at 07:53:53.
Four ChessGuru accounts share one Lichess handle, so four copies
of that one game exist:

    user_A  imported 07:53:55  read 07:54:45
    user_B  imported 07:56:26  read 07:57:04   <- he was the caller
    user_C  imported 07:56:49  read 07:57:51
    user_D  imported 08:23:50  read 08:24:34

Two faults that produced:

  * the caller's OWN copy was preferred whether or not it had been read, so
    when his own unread copy landed at 07:56:26 this route could answer "not
    read yet" while a fully read copy had existed since 07:54:45. On screen
    that is a review button that appears and then disappears.
  * the sibling branch used an unsorted find_one over four candidates, so
    which copy came back was whatever the scan reached first.

The rule these tests hold: a read copy beats an unread one, whoever holds it,
and the answer can only ever move forwards.
"""
import importlib
import os
import sys
import types

import pytest


GAME = "oywlkXd3"
CALLER = "user_B"
SIBLING = "user_A"
HANDLE = "a-player-handle"   # a placeholder; never a real handle


class FakeGames:
    """db.games, holding one row per account for one Lichess game."""

    def __init__(self, rows):
        self.rows = list(rows)

    async def find_one(self, where, fields=None):
        for row in self.rows:
            if row.get("platform_game_id") != where.get("platform_game_id"):
                continue
            who = where.get("user_id")
            if isinstance(who, dict):
                if row["user_id"] not in who.get("$in", []):
                    continue
            elif who is not None and row["user_id"] != who:
                continue
            if "is_analyzed" in where and bool(row.get("is_analyzed")) != where["is_analyzed"]:
                continue
            return {"game_id": row["game_id"], "is_analyzed": row.get("is_analyzed", False)}
        return None


class FakeUsers:
    def __init__(self, handles):
        self.handles = dict(handles)

    async def find_one(self, where, fields=None):
        uid = where.get("user_id")
        if uid in self.handles:
            return {"lichess_username": self.handles[uid]}
        return None

    async def distinct(self, field, where):
        return list(self.handles)


class FakeDb:
    def __init__(self, rows, handles):
        self.games = FakeGames(rows)
        self.users = FakeUsers(handles)


def a_route():
    os.environ.setdefault("MONGO_URL", "mongodb://127.0.0.1:27017")
    os.environ.setdefault("DB_NAME", "test_database")
    return importlib.import_module("routes.live_play")


def rows(**read):
    """One row per account; pass account=True for the copies already read."""
    out = []
    for i, uid in enumerate(
        (SIBLING, CALLER, "user_C", "user_D")
    ):
        out.append({
            "user_id": uid,
            "platform_game_id": GAME,
            "game_id": f"g{i}_{uid}",
            "is_analyzed": bool(read.get(uid, False)),
        })
    return out


async def ask(route, db_rows):
    module = a_route()
    was = module.db
    module.db = FakeDb(db_rows, {
        SIBLING: HANDLE, CALLER: HANDLE,
        "user_C": HANDLE, "user_D": HANDLE,
    })
    try:
        user = types.SimpleNamespace(user_id=CALLER)
        return await module.live_review(GAME, user=user)
    finally:
        module.db = was


@pytest.mark.asyncio
async def test_a_read_copy_wins_over_our_own_unread_one():
    """The exact 07:56:26 moment: his own copy has just landed, unread, and a
    read copy has been sitting there since 07:54:45."""
    route = a_route()
    answer = await ask(route, rows(**{SIBLING: True, CALLER: False}))
    assert answer["ready"] is True
    assert answer["game_id"] == f"g0_{SIBLING}"


@pytest.mark.asyncio
async def test_our_own_read_copy_is_preferred_when_there_is_one():
    """Ownership still wins between two copies that are BOTH read."""
    route = a_route()
    answer = await ask(route, rows(**{SIBLING: True, CALLER: True}))
    assert answer["ready"] is True
    assert answer["game_id"] == f"g1_{CALLER}"


@pytest.mark.asyncio
async def test_an_unread_sibling_never_replaces_our_own_unread_copy():
    """Trading one unread copy for another changes nothing and only risks
    sending the student to someone else's row."""
    route = a_route()
    answer = await ask(route, rows())
    assert answer["ready"] is False
    assert answer["imported"] is True
    assert answer["game_id"] == f"g1_{CALLER}"


@pytest.mark.asyncio
async def test_a_sibling_copy_is_used_when_we_have_none_of_our_own():
    """The 07:53:55 moment: only the sibling copy exists at all."""
    route = a_route()
    only = [r for r in rows(**{SIBLING: True}) if r["user_id"] == SIBLING]
    answer = await ask(route, only)
    assert answer["ready"] is True
    assert answer["game_id"] == f"g0_{SIBLING}"


@pytest.mark.asyncio
async def test_no_copy_anywhere_is_a_normal_not_yet():
    route = a_route()
    answer = await ask(route, [])
    assert answer["ready"] is False
    assert answer["imported"] is False
    # The coach's first words ride along on this route and are None here:
    # no game is in memory in this test. See test_game_end_first_words.py.
    assert answer["first_words"] is None
    assert set(answer) == {"ready", "imported", "first_words"}


@pytest.mark.asyncio
async def test_the_answer_only_ever_moves_forward_over_the_whole_timeline():
    """Replay the four imports in the order they really happened and check the
    answer never goes from ready back to not-ready."""
    route = a_route()
    timeline = [
        [],                                              # 07:53:53 game ends
        [dict(rows()[0], is_analyzed=False)],            # 07:53:55 sibling in
        [dict(rows()[0], is_analyzed=True)],             # 07:54:45 sibling read
        [dict(rows()[0], is_analyzed=True), rows()[1]],  # 07:56:26 his copy in
        [dict(rows()[0], is_analyzed=True), dict(rows()[1], is_analyzed=True)],
    ]
    seen = []
    for state in timeline:
        seen.append((await ask(route, state))["ready"])
    assert seen == [False, False, True, True, True], seen
    assert not any(
        seen[i] and not seen[i + 1] for i in range(len(seen) - 1)
    ), f"the answer went backwards: {seen}"
