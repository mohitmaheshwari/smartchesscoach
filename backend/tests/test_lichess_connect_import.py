"""Connecting Lichess brings the player's games in.

Until 2026-12-10 the callback called sync_user_games with a `platform` argument
it does not take and without the user record it needs. The error was caught and
logged as "non-fatal", so connecting imported nothing.
"""
import asyncio
from unittest.mock import create_autospec

import httpx
import journey_service as js
import routes.analysis as ra
import routes.oauth as ro
from fastapi import BackgroundTasks
from tests.test_first_game import DB, FULL, Coll

REAL_CLIENT, REAL_SYNC = httpx.AsyncClient, js.sync_user_games
MOVES = FULL.split("\n\n")[1]


def lichess_pgn(gid, day, result="1-0", variant="Standard"):
    return (f'[Event "Rated rapid game"]\n[Site "https://lichess.org/{gid}"]\n[Date "2026.12.{day:02d}"]\n'
            f'[White "Me"]\n[Black "opp"]\n[Result "{result}"]\n[UTCDate "2026.12.{day:02d}"]\n'
            f'[Variant "{variant}"]\n[TimeControl "600+0"]\n\n{MOVES} {result}')


GAMES = [lichess_pgn("abcdefg1", 9),
         lichess_pgn("abcdefg2", 8, "0-1", "Racing Kings"),
         lichess_pgn("abcdefg3", 7, "0-1"),
         lichess_pgn("abcdefg4", 6, variant="Chess960"),
         lichess_pgn("abcdefg5", 5, "0-1")]


class Users(Coll):
    async def update_one(self, q, u):
        doc = await self.find_one(q)
        doc.update(u["$set"])


class States(Coll):
    async def delete_one(self, _q):
        self.docs.clear()


def connect(monkeypatch, sync=None, games_status=200):
    """One whole callback: returns (redirect, db, sync mock, run-the-rest)."""
    db = DB()
    db.users = Users([{"user_id": "u1"}])
    db.oauth_states = States([{"user_id": "u1", "state": "s", "code_verifier": "v"}])

    def answer(request):
        path = request.url.path
        if path == "/api/token":
            return httpx.Response(200, json={"access_token": "t"})
        if path == "/api/account":
            return httpx.Response(200, json={"username": "Me", "perfs": {}})
        assert path == "/api/games/user/Me"
        return httpx.Response(games_status, text="\n\n\n".join(GAMES))

    monkeypatch.setattr(httpx, "AsyncClient", lambda **k: REAL_CLIENT(transport=httpx.MockTransport(answer)))
    # autospec: a call the real function would refuse fails here too.
    sync = create_autospec(REAL_SYNC, side_effect=sync)
    monkeypatch.setattr(js, "sync_user_games", sync)
    monkeypatch.setattr(ro, "db", db)
    monkeypatch.setattr(ra, "db", db)
    tasks = BackgroundTasks()
    redirect = asyncio.run(ro.lichess_callback(tasks, code="c", state="s"))
    return redirect, db, sync, lambda: asyncio.run(tasks())


def test_the_redirect_does_not_wait_for_the_games(monkeypatch):
    redirect, db, sync, _ = connect(monkeypatch)
    assert redirect.status_code == 307 and "lichess_connected=true" in redirect.headers["location"]
    assert db.games.docs == [] and not sync.called


def test_connecting_brings_the_games_in_without_variants(monkeypatch):
    _, db, _, rest = connect(monkeypatch)
    rest()
    assert {g["platform_game_id"] for g in db.games.docs} == {"abcdefg1", "abcdefg3", "abcdefg5"}


def test_the_newest_loss_is_the_first_game_analysed(monkeypatch):
    _, db, _, rest = connect(monkeypatch)
    rest()
    ids = {g["game_id"]: g["platform_game_id"] for g in db.games.docs}
    rows = db.analysis_queue.docs
    assert [r["priority"] for r in rows] == [100, 10, 10]
    assert ids[rows[0]["game_id"]] == "abcdefg3"


def test_the_sync_gets_the_connected_user(monkeypatch):
    _, db, sync, rest = connect(monkeypatch)
    rest()
    (_, user_id, user_doc), _ = sync.call_args
    assert user_id == "u1" and user_doc["lichess_username"] == "Me"


def test_one_failing_does_not_stop_the_other(monkeypatch):
    _, db, sync, rest = connect(monkeypatch, games_status=429)
    rest()
    assert db.games.docs == [] and sync.called
    _, db, _, rest = connect(monkeypatch, sync=RuntimeError("down"))
    rest()
    assert len(db.games.docs) == 3
