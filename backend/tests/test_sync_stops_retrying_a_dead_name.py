"""The sync must stop retrying a name the platform says does not exist.

Measured on prod 2026-12-09: one student's `chess_com_username` was "p" and
`lichess_username` "u". quick_sync_loop selects any account with a non-empty
username and runs every five minutes, so those two names were fetched for ever
and could never return a game.

No network and no Mongo here: `account_exists` is replaced, and the database is
a small fake that records its writes.
"""
import asyncio
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import journey_service as js  # noqa: E402
from services import platform_account as pa  # noqa: E402


class FakeCollection:
    def __init__(self, count=0):
        self._count = count
        self.updates = []

    async def count_documents(self, query, limit=None):
        self.last_count_query = query
        return self._count

    async def update_one(self, query, update):
        self.updates.append((query, update))


class FakeDB:
    def __init__(self, game_count=0):
        self.users = FakeCollection()
        self.games = FakeCollection(count=game_count)


# --- the marker --------------------------------------------------------------

def test_a_name_marked_missing_is_recognised():
    doc = {"chesscom_link_state": {"state": "not_found", "username": "p"}}
    assert js.link_marked_missing(doc, "chess.com", "p") is True


def test_the_marker_ignores_case_like_every_other_name_comparison():
    doc = {"lichess_link_state": {"state": "not_found", "username": "Ghost"}}
    assert js.link_marked_missing(doc, "lichess", "ghost") is True


def test_correcting_the_name_unblocks_the_sync_with_nothing_resetting_it():
    """The marker stores the name it was written for, so a typo fixed in the
    welcome form is synced immediately."""
    doc = {"chesscom_link_state": {"state": "not_found", "username": "p"}}
    assert js.link_marked_missing(doc, "chess.com", "pragg") is False


def test_no_marker_and_an_unrelated_state_do_not_block():
    assert js.link_marked_missing({}, "chess.com", "p") is False
    assert js.link_marked_missing(
        {"chesscom_link_state": {"state": "ok", "username": "p"}}, "chess.com", "p") is False


def test_the_marker_is_per_platform():
    doc = {"chesscom_link_state": {"state": "not_found", "username": "p"}}
    assert js.link_marked_missing(doc, "lichess", "p") is False


def test_an_unknown_platform_never_blocks():
    assert js.link_marked_missing({"x": 1}, "playchess", "p") is False


def test_mark_link_missing_writes_the_name_it_checked():
    db = FakeDB()
    asyncio.run(js.mark_link_missing(db, "u1", "lichess", "u"))
    query, update = db.users.updates[0]
    assert query == {"user_id": "u1"}
    written = update["$set"]["lichess_link_state"]
    assert written["state"] == "not_found"
    assert written["username"] == "u"
    assert written["checked_at"] is not None


def test_mark_link_missing_on_an_unknown_platform_writes_nothing():
    db = FakeDB()
    asyncio.run(js.mark_link_missing(db, "u1", "playchess", "u"))
    assert db.users.updates == []


# --- settling an empty link --------------------------------------------------

def _patch_exists(monkeypatch, answer, calls=None):
    async def fake(username, platform, client=None):
        if calls is not None:
            calls.append((username, platform))
        return answer
    monkeypatch.setattr(pa, "account_exists", fake)


def test_a_name_the_platform_404s_is_marked_and_stops_being_retried(monkeypatch):
    db = FakeDB(game_count=0)
    _patch_exists(monkeypatch, pa.NOT_FOUND)
    assert asyncio.run(js.settle_empty_link(db, "u1", "chess.com", "p")) is True
    assert db.users.updates[0][1]["$set"]["chesscom_link_state"]["state"] == "not_found"


def test_a_real_newcomer_with_no_games_yet_is_never_marked(monkeypatch):
    """The whole reason the games list cannot answer this question."""
    db = FakeDB(game_count=0)
    _patch_exists(monkeypatch, pa.EXISTS)
    assert asyncio.run(js.settle_empty_link(db, "u1", "chess.com", "newcomer")) is False
    assert db.users.updates == []


def test_an_outage_marks_nothing(monkeypatch):
    db = FakeDB(game_count=0)
    _patch_exists(monkeypatch, pa.UNAVAILABLE)
    assert asyncio.run(js.settle_empty_link(db, "u1", "lichess", "ghost")) is False
    assert db.users.updates == []


def test_a_link_that_has_ever_produced_a_game_is_not_even_asked_about(monkeypatch):
    calls = []
    db = FakeDB(game_count=1)
    _patch_exists(monkeypatch, pa.NOT_FOUND, calls)
    assert asyncio.run(js.settle_empty_link(db, "u1", "chess.com", "hikaru")) is False
    assert calls == []
    assert db.users.updates == []


def test_the_game_count_is_scoped_to_this_user_and_platform(monkeypatch):
    db = FakeDB(game_count=0)
    _patch_exists(monkeypatch, pa.EXISTS)
    asyncio.run(js.settle_empty_link(db, "u1", "lichess", "ghost"))
    assert db.games.last_count_query == {"user_id": "u1", "platform": "lichess"}


def test_a_failure_anywhere_in_the_check_never_breaks_the_sync(monkeypatch):
    async def boom(username, platform, client=None):
        raise RuntimeError("profile endpoint exploded")
    monkeypatch.setattr(pa, "account_exists", boom)
    db = FakeDB(game_count=0)
    assert asyncio.run(js.settle_empty_link(db, "u1", "chess.com", "p")) is False
    assert db.users.updates == []


# --- the sync itself ---------------------------------------------------------

def test_sync_user_games_returns_without_fetching_when_both_names_are_dead(monkeypatch):
    """Both quick_sync_loop and run_background_sync come through this function,
    so the one gate covers both."""
    fetched = []

    async def never(*args, **kwargs):
        fetched.append(args)
        return []

    monkeypatch.setattr(js, "fetch_recent_chesscom_games", never)
    monkeypatch.setattr(js, "fetch_recent_lichess_games", never)

    user_doc = {
        "user_id": "u1",
        "chess_com_username": "p",
        "lichess_username": "u",
        "chesscom_link_state": {"state": "not_found", "username": "p"},
        "lichess_link_state": {"state": "not_found", "username": "u"},
    }
    assert asyncio.run(js.sync_user_games(FakeDB(), "u1", user_doc)) == 0
    assert fetched == []


def test_a_live_platform_still_syncs_when_the_other_one_is_dead(monkeypatch):
    """The gate is per platform: one bad name must not silence the good one."""
    seen = []

    async def chesscom_never(*args, **kwargs):
        seen.append("chess.com")
        return []

    async def lichess_fetch(*args, **kwargs):
        seen.append("lichess")
        return []

    monkeypatch.setattr(js, "fetch_recent_chesscom_games", chesscom_never)
    monkeypatch.setattr(js, "fetch_recent_lichess_games", lichess_fetch)
    monkeypatch.setattr(js, "_record_skipped", lambda *a, **k: _noop())
    monkeypatch.setattr(js, "settle_empty_link", lambda *a, **k: _noop_false())

    user_doc = {
        "user_id": "u1",
        "chess_com_username": "p",
        "lichess_username": "realname",
        "chesscom_link_state": {"state": "not_found", "username": "p"},
    }
    asyncio.run(js.sync_user_games(FakeDB(), "u1", user_doc))
    assert seen == ["lichess"]


# --- what the connect page is told -------------------------------------------
# The sync stopping is not enough on its own: the student still has to be told.
# The connect form fills itself in from the stored names and treats a name it
# already has as checked, so a dead stored name has to reach the page. These
# cover platform_account.dead_links, which /auth/me carries.

def test_a_dead_stored_name_is_reported_to_the_page():
    doc = {"chess_com_username": "p",
           "chesscom_link_state": {"state": "not_found", "username": "p"}}
    assert pa.dead_links(doc) == [pa.CHESSCOM]


def test_both_names_dead_are_both_reported():
    doc = {
        "chess_com_username": "p", "lichess_username": "u",
        "chesscom_link_state": {"state": "not_found", "username": "p"},
        "lichess_link_state": {"state": "not_found", "username": "u"},
    }
    assert sorted(pa.dead_links(doc)) == sorted([pa.CHESSCOM, pa.LICHESS])


def test_a_state_left_over_from_a_name_since_corrected_is_not_reported():
    # The whole reason this is name-scoped. Telling a student their good name
    # is missing would be worse than saying nothing.
    doc = {"chess_com_username": "hikaru",
           "chesscom_link_state": {"state": "not_found", "username": "p"}}
    assert pa.dead_links(doc) == []


def test_a_name_the_platform_has_is_not_reported():
    doc = {"chess_com_username": "hikaru",
           "chesscom_link_state": {"state": "exists", "username": "hikaru"}}
    assert pa.dead_links(doc) == []


def test_a_student_with_no_link_state_at_all_gets_nothing():
    assert pa.dead_links({"chess_com_username": "hikaru"}) == []
    assert pa.dead_links({}) == []
    assert pa.dead_links(None) == []


def test_the_older_chesscom_username_field_is_read_too():
    # Both spellings exist in prod. The state is keyed to the platform, not to
    # whichever field that student's document happens to use.
    doc = {"chesscom_username": "p",
           "chesscom_link_state": {"state": "not_found", "username": "p"}}
    assert pa.dead_links(doc) == [pa.CHESSCOM]


def test_the_page_is_told_regardless_of_case():
    doc = {"chess_com_username": "ExamplePlayer",
           "chesscom_link_state": {"state": "not_found", "username": "exampleplayer"}}
    assert pa.dead_links(doc) == [pa.CHESSCOM]


def test_the_projection_asks_for_everything_dead_links_reads():
    # /auth/me reads the user document once, with this projection. A field
    # dead_links needs but the projection drops would silently report nothing.
    needed = {"chesscom_link_state", "lichess_link_state"}
    for fields in pa.USERNAME_FIELD.values():
        needed.update(fields)
    assert needed <= set(pa.LINK_STATE_PROJECTION)


async def _noop():
    return None


async def _noop_false():
    return False
