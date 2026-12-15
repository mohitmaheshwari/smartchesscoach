"""Play with Coach games on the Watch page (tester report 2026-12-14, retest at release 119).

1. "Your coach could not prepare this game" on every coach game. The PC worker's log
   gives one reason for all 8 coach failures since 2026-12-03: "no rating for the
   player in the PGN". A coach game's PGN is moves only. The press now stores the
   student's coaching rating on the queue row when the PGN has none, and the worker
   uses it.
2. The list showed "italian_game" and "italian_game_black", the curriculum keys a
   coach game stores in opening_name.
"""
import asyncio
import importlib.util
import os

from routes import coach_watch as r
from tests.test_watch_games import _db, _User, _view

COACH_PGN = "1. e4 e5 2. Nf3 Nc6 3. Bc4 Bc5 *"
RATED_PGN = '[WhiteElo "1432"]\n[BlackElo "1500"]\n\n1. e4 e5 *'


def _coach_db(pgn=COACH_PGN, **game):
    return _db(games=[{"game_id": "coach_1", "user_id": "u", "user_color": "white", "result": "*",
                       "pgn": pgn, "opponent_name": "Coach", "imported_at": "2026-12-14",
                       "platform": "coach", **game}],
               watch_sessions=[], watch_queue=[])


def _setup(monkeypatch, db, rating=1180):
    import services.rating_resolver as rr
    asked = []

    async def resolve(_db, user_id, **kw):
        asked.append(user_id)
        return {"rating": rating, "source": "recent_game_median"}

    monkeypatch.setattr(r, "db", db)
    monkeypatch.setattr(r, "user_scope_filter", lambda u: {"user_id": u.user_id})
    monkeypatch.setattr(r, "public_session", _view)
    monkeypatch.setattr(rr, "resolve_coaching_rating", resolve)
    r._speed_cache.update(at=0.0, speed=None)
    return asked


class TestThePressStoresARating:
    def test_a_coach_game_gets_the_students_rating(self, monkeypatch):
        db = _coach_db()
        asked = _setup(monkeypatch, db)
        asyncio.run(r.request_watch("coach_1", _User()))
        row = db.watch_queue.docs[0]
        assert row["status"] == "queued" and row["source"] == "pressed"
        assert row["viewer_rating"] == 1180 and asked == ["u"]

    def test_a_game_with_its_own_rating_is_left_to_the_pgn(self, monkeypatch):
        db = _coach_db(pgn=RATED_PGN)
        asked = _setup(monkeypatch, db)
        asyncio.run(r.request_watch("coach_1", _User()))
        assert "viewer_rating" not in db.watch_queue.docs[0] and asked == []

    def test_try_again_on_a_failed_coach_game_stores_it_too(self, monkeypatch):
        db = _coach_db()
        db.watch_queue.docs.append({"game_id": "coach_1", "status": "failed", "source": "pressed",
                                    "attempts": 1, "last_error": "ValueError: no rating for the player in the PGN"})
        _setup(monkeypatch, db)
        asyncio.run(r.request_watch("coach_1", _User()))
        row = db.watch_queue.docs[0]
        assert row["status"] == "queued" and row["viewer_rating"] == 1180

    def test_no_rating_found_still_queues(self, monkeypatch):
        db = _coach_db()
        _setup(monkeypatch, db, rating=None)
        asyncio.run(r.request_watch("coach_1", _User()))
        row = db.watch_queue.docs[0]
        assert row["status"] == "queued" and "viewer_rating" not in row

    def test_the_pgn_rating_is_read_for_the_students_side(self):
        assert r._pgn_rating(RATED_PGN, "white") and r._pgn_rating(RATED_PGN, "black")
        assert not r._pgn_rating('[WhiteElo "?"]\n\n1. e4 *', "white")
        assert not r._pgn_rating(COACH_PGN, "white")


def _worker():
    path = os.path.join(os.path.dirname(__file__), "..", "scripts", "watch_session_worker.py")
    spec = importlib.util.spec_from_file_location("watch_session_worker_under_test", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class TestTheWorkerUsesIt:
    def _build(self, monkeypatch, game, fallback):
        w = _worker()
        seen = {}
        import services.watch_session as ws

        def fake_build_session(game, elo, *a, **k):
            seen["elo"] = elo
            return {"counts": {}}

        monkeypatch.setattr(ws, "build_session", fake_build_session)
        monkeypatch.setattr(w, "student_slice", lambda uid: None)

        class _Tools:
            natural = None
            def fresh_pool(self): return None

        w.build(game, _Tools(), fallback_elo=fallback)
        return seen["elo"]

    def test_a_coach_game_builds_at_the_stored_rating(self, monkeypatch):
        game = {"user_id": "u", "user_color": "white", "pgn": COACH_PGN}
        assert self._build(monkeypatch, game, 1180) == 1180

    def test_the_pgn_rating_comes_first(self, monkeypatch):
        game = {"user_id": "u", "user_color": "white", "pgn": RATED_PGN}
        assert self._build(monkeypatch, game, 1180) == 1432

    def test_no_rating_anywhere_still_says_why(self, monkeypatch):
        import pytest
        game = {"user_id": "u", "user_color": "white", "pgn": COACH_PGN}
        with pytest.raises(ValueError, match="no rating"):
            self._build(monkeypatch, game, None)


class TestTheOpeningIsAName:
    def _row(self, monkeypatch, **game):
        db = _coach_db(**game)
        _setup(monkeypatch, db)
        return asyncio.run(r.watch_games(_User()))["games"][0]

    def test_a_coach_games_key_shows_the_curriculum_name(self, monkeypatch):
        assert self._row(monkeypatch, opening_name="italian_game")["opening"] == "Italian Game"
        assert (self._row(monkeypatch, opening_name="italian_game_black")["opening"]
                == "Italian Game (Black side)")

    def test_the_opening_key_is_read_first(self, monkeypatch):
        row = self._row(monkeypatch, opening_name="something_else", opening_key="caro_kann")
        assert row["opening"] == "Caro-Kann Defense"

    def test_an_imported_games_name_is_left_as_it_is(self, monkeypatch):
        row = self._row(monkeypatch, opening_name="Sicilian Defense: Najdorf Variation")
        assert row["opening"] == "Sicilian Defense: Najdorf Variation"

    def test_an_unknown_key_shows_nothing(self, monkeypatch):
        assert self._row(monkeypatch, opening_name="zzz_not_a_curriculum_key")["opening"] == ""
