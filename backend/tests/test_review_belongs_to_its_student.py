"""A game review opens for the student who played it, and for a reviewer.

GET /api/coach/decryption/v5/{game_id} read the stored review by game id alone,
so anyone signed in who had a game's id was given that student's review -- and
if its cards were missing or out of date, they were cleared and rewritten as the
visitor's own.
"""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import routes.coach as coach
from routes.auth import User, get_current_user
from services.game_decryption_v5_service import V5_COACHING_VERSION

GAME = "ashas-game"
SECRET = "Asha left her knight where it could be taken."


class _Cursor:
    async def to_list(self, length=None):
        return []

    def sort(self, *a, **k):
        return self

    limit = sort


class _Coll:
    """One stored document, or none; remembers every write."""

    def __init__(self, doc=None):
        self.doc, self.writes = doc, []

    async def find_one(self, query, projection=None, **k):
        if self.doc is None:
            return None
        if any(self.doc.get(key) != value for key, value in query.items()):
            return None
        return dict(self.doc)

    def find(self, *a, **k):
        return _Cursor()

    async def update_one(self, *a, **k):
        self.writes.append(a)

    insert_one = update_one


class _Db:
    def __init__(self, cards=True, version=V5_COACHING_VERSION):
        analysis = {"game_id": GAME, "user_id": "asha", "decryption_v5_version": version}
        if cards:
            analysis["decryption_v5_data"] = [
                {"move_number": 4, "move_san": "Nd4", "is_user_move": True, "caption": SECRET}]
        self._colls = {
            "games": _Coll({"game_id": GAME, "user_id": "asha", "pgn": "1. e4 e5 *",
                            "user_color": "white"}),
            "game_analyses": _Coll(analysis),
        }

    def __getattr__(self, name):
        return self._colls.setdefault(name, _Coll())

    __getitem__ = __getattr__


def _open(monkeypatch, db, user_id, game_id=GAME, is_reviewer=False, query=""):
    monkeypatch.setattr(coach, "db", db)
    app = FastAPI()
    app.include_router(coach.router, prefix="/api")
    app.dependency_overrides[get_current_user] = lambda: User(
        user_id=user_id, email=f"{user_id}@example.com", name=user_id, is_reviewer=is_reviewer)
    return TestClient(app).get(f"/api/coach/decryption/v5/{game_id}{query}")


def test_another_student_is_not_given_the_review(monkeypatch):
    res = _open(monkeypatch, _Db(), "ben")
    assert res.status_code == 404
    assert SECRET not in res.text


def test_the_student_who_played_it_still_gets_it(monkeypatch):
    res = _open(monkeypatch, _Db(), "asha")
    assert res.status_code == 200
    assert res.json()["status"] == "complete"
    assert SECRET in res.text


def test_a_reviewer_still_gets_any_game(monkeypatch):
    res = _open(monkeypatch, _Db(), "rita", is_reviewer=True)
    assert res.status_code == 200
    assert SECRET in res.text


@pytest.mark.parametrize("db", [
    pytest.param(lambda: _Db(version=V5_COACHING_VERSION - 1), id="out of date"),
    pytest.param(lambda: _Db(cards=False), id="not written yet"),
])
def test_another_student_changes_nothing(monkeypatch, db):
    db = db()
    res = _open(monkeypatch, db, "ben")
    assert res.status_code == 404
    assert db.game_analyses.writes == []


def test_a_refusal_does_not_say_the_game_exists(monkeypatch):
    theirs = _open(monkeypatch, _Db(), "ben")
    nobodys = _open(monkeypatch, _Db(), "ben", game_id="no-such-game")
    assert (theirs.status_code, theirs.json()) == (nobodys.status_code, nobodys.json())


def test_asking_for_a_review_version_does_not_get_round_it(monkeypatch):
    res = _open(monkeypatch, _Db(), "ben", query="?review_variant=A")
    assert res.status_code in (403, 404)
    assert SECRET not in res.text


def test_when_the_owner_cannot_be_looked_up_nothing_is_shown(monkeypatch):
    db = _Db()

    async def down(*a, **k):
        raise RuntimeError("database down")

    monkeypatch.setattr(db.games, "find_one", down)
    res = _open(monkeypatch, db, "ben")
    assert SECRET not in res.text
