"""The game he just finished on our board is the next one analysed.

Before this, a game played through ChessGuru's own Lichess board went into
`analysis_queue` at LIVE_GAME_PRIORITY (10), the same as a game he finished on
lichess.org an hour ago with nobody watching. Three things followed from that,
all read off the code on 21 Dec:

  * it loses to any pending first-sync row, which sit at 20..30;
  * the express worker takes nothing below 100 (`ANALYSIS_MIN_PRIORITY=100` on
    the prod express container, read from it that day), so it never got the
    4-CPU worker;
  * the two `>= FIRST_GAME_PRIORITY` speed-ups in analysis_worker.py -- the
    early first-moment publish and the wider engine fan-out -- never fired.

Meanwhile the page he is sitting on says "your review opens the moment it
ends". So it now goes in at FIRST_GAME_PRIORITY, with the same express hold a
new student's first game gets.

Nothing new is stored to make that possible. The guard's own row already
carries the Lichess id (`register_live_game` writes it and `release_live_game`
only sets the status and the finish time), and it is upserted on user_id, so it
names at most the student's most recent game -- which is what bounds this to
one game per student rather than a backlog.
"""
import asyncio
from datetime import datetime, timedelta, timezone

import journey_service as js
from services.first_game import EXPRESS_HOLD_FIELD, FIRST_GAME_PRIORITY
from services.live_play_guard import COLLECTION, just_finished_game
from tests.test_sync_end_to_end import BLITZ, DB

# A second game eligible for analysis. BULLET from that module is deliberately
# NOT used here: bullet games get a record and are never queued, so a test
# built on it would have had only one row to compare and would have passed
# while proving nothing.
BLITZ_TWO = {**BLITZ, "id": "blitz002",
             "pgn": BLITZ["pgn"].replace("blitz001", "blitz002")}


def _row(status="finished", ago=timedelta(minutes=2), game_id="blitz001"):
    return {"user_id": "u1", "lichess_game_id": game_id, "status": status,
            "started_at": (datetime.now(timezone.utc) - timedelta(minutes=10)).isoformat(),
            "finished_at": (datetime.now(timezone.utc) - ago).isoformat()}


def _db_with(row=None):
    db = DB()
    if row is not None:
        db[COLLECTION].docs.append(row)
    return db


# --------------------------------------------------------------- the reader


def test_a_game_finished_on_our_board_a_moment_ago_is_named():
    got = asyncio.run(just_finished_game(_db_with(_row()), "u1"))
    assert got == "blitz001"


def test_a_game_still_being_played_is_not_named():
    """The row says "playing" until the game ends. Promoting it then would put
    a game in the queue while its own moves are still being made."""
    got = asyncio.run(just_finished_game(_db_with(_row(status="playing")), "u1"))
    assert got is None


def test_a_game_finished_longer_than_an_hour_ago_is_not_named():
    """The row survives until his next game, so without this window the same
    game would be promoted again every time it is re-synced, days later."""
    db = _db_with(_row(ago=timedelta(hours=3)))
    assert asyncio.run(just_finished_game(db, "u1")) is None
    # And the window is the only thing stopping it: widen it and it comes back.
    assert asyncio.run(
        just_finished_game(db, "u1", within=timedelta(hours=6))) == "blitz001"


def test_nothing_to_read_is_not_an_error():
    assert asyncio.run(just_finished_game(_db_with(), "u1")) is None
    assert asyncio.run(just_finished_game(None, "u1")) is None
    assert asyncio.run(just_finished_game(
        _db_with({**_row(), "lichess_game_id": ""}), "u1")) is None
    assert asyncio.run(just_finished_game(
        _db_with({**_row(), "finished_at": "not a time"}), "u1")) is None
    # A row with no finish time at all is not evidence that it is fresh.
    no_stamp = _row()
    no_stamp.pop("finished_at")
    assert asyncio.run(just_finished_game(_db_with(no_stamp), "u1")) is None


def test_another_students_row_is_not_read():
    db = _db_with({**_row(), "user_id": "someone_else"})
    assert asyncio.run(just_finished_game(db, "u1")) is None


def test_a_database_that_raises_does_not_stop_the_sync():
    """This read is bookkeeping. A sync must still store his games without it."""
    class Angry:
        def __getitem__(self, name):
            return self

        async def find_one(self, *a, **k):
            raise RuntimeError("mongo is having a day")

    assert asyncio.run(just_finished_game(Angry(), "u1")) is None


# ------------------------------------------------------- through a whole sync


def _sync(monkeypatch, db, games=(BLITZ,)):
    async def fake_lichess(username, since):
        return list(games)

    monkeypatch.setattr(js, "fetch_recent_lichess_games", fake_lichess)
    user = {"user_id": "u1", "lichess_username": "me",
            "last_game_sync": "2026-11-01T00:00:00+00:00"}
    asyncio.run(js.sync_user_games(db, "u1", user))
    return {q["game_id"]: q for q in db.analysis_queue.docs}


def test_the_game_he_just_played_is_queued_at_the_front(monkeypatch):
    db = _db_with(_row())
    queued = _sync(monkeypatch, db)
    assert queued, "the sync queued nothing at all"
    row = next(iter(queued.values()))
    assert row["priority"] == FIRST_GAME_PRIORITY, row
    assert EXPRESS_HOLD_FIELD in row, (
        "a rushed game needs the express hold, or a 1-CPU worker takes it first")


def test_the_same_game_without_the_guard_row_stays_where_it_was(monkeypatch):
    """The control. Same game, same sync, no row saying he played it here.

    The number it keeps is the ordinary routine-sync one -- 9 here, since this
    fixture's game is weeks old and so is not even counted as fresh. The point
    of the assertion is that nothing about this change touches it.
    """
    queued = _sync(monkeypatch, _db_with())
    row = next(iter(queued.values()))
    assert row["priority"] < js.LIVE_GAME_PRIORITY + 1, row
    assert row["priority"] < FIRST_GAME_PRIORITY, row
    assert EXPRESS_HOLD_FIELD not in row


def test_only_the_game_the_row_names_is_rushed(monkeypatch):
    """Two games in one sync. The row names one of them; the other is ordinary.

    This is what keeps it to one game per student: the guard upserts on
    user_id, so only his most recent game can ever be the named one.
    """
    db = _db_with(_row(game_id="blitz002"))
    queued = _sync(monkeypatch, db, games=(BLITZ, BLITZ_TWO))
    assert len(queued) == 2, queued
    rushed = [q for q in queued.values() if q["priority"] == FIRST_GAME_PRIORITY]
    ordinary = [q for q in queued.values() if q["priority"] != FIRST_GAME_PRIORITY]
    assert len(rushed) == 1 and len(ordinary) == 1, queued
    assert EXPRESS_HOLD_FIELD in rushed[0]
    assert EXPRESS_HOLD_FIELD not in ordinary[0]


def test_a_game_still_live_is_not_rushed_through_the_sync(monkeypatch):
    queued = _sync(monkeypatch, _db_with(_row(status="playing")))
    assert all(q["priority"] != FIRST_GAME_PRIORITY for q in queued.values()), queued


def test_an_hour_old_finished_row_does_not_rush_a_resync(monkeypatch):
    queued = _sync(monkeypatch, _db_with(_row(ago=timedelta(hours=3))))
    assert all(q["priority"] != FIRST_GAME_PRIORITY for q in queued.values()), queued
