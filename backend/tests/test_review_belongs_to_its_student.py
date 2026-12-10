"""A game opens for the student who played it, and for a reviewer.

These routes read a stored analysis by game id alone, so anyone signed in who
had a game's id was given that student's review, scores or positions -- and if
the review's cards were missing or out of date, they were cleared and rewritten
as the visitor's own. routes/game_access.py is the one check.
"""
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import routes.calculation_test as calculation_test
import routes.coach as coach
import routes.coach_advanced as coach_advanced
import routes.thinking as thinking
from routes.auth import User, get_current_user
from services.game_decryption_v5_service import V5_COACHING_VERSION

GAME = "ashas-game"
SECRET = "Asha left her knight where it could be taken."
FEN = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"
ROUTES = (coach, coach_advanced, thinking, calculation_test)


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
        analysis = {
            "game_id": GAME, "user_id": "asha", "decryption_v5_version": version,
            "stockfish_analysis": {"move_evaluations": [
                {"move_number": 4, "move": "Nd4", "cp_loss": 400, "evaluation": "blunder",
                 "fen_before": FEN}]},
        }
        if cards:
            analysis["decryption_data"] = [{"your_focus": SECRET}]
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


def _client(monkeypatch, db, user_id, is_reviewer=False):
    app = FastAPI()
    for module in ROUTES:
        monkeypatch.setattr(module, "db", db)
        app.include_router(module.router, prefix="/api")
    app.dependency_overrides[get_current_user] = lambda: User(
        user_id=user_id, email=f"{user_id}@example.com", name=user_id, is_reviewer=is_reviewer)
    return TestClient(app)


def _open(monkeypatch, db, user_id, game_id=GAME, is_reviewer=False, query=""):
    client = _client(monkeypatch, db, user_id, is_reviewer)
    return client.get(f"/api/coach/decryption/v5/{game_id}{query}")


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


# --- the other routes that are handed a game id ------------------------------

OTHERS = {
    "the old review": lambda c, g: c.get(f"/api/coach/decryption/{g}"),
    "captions": lambda c, g: c.get(f"/api/coach/decryption/per-move/{g}"),
    "move facts": lambda c, g: c.get(f"/api/coach/decryption/facts/{g}"),
    "thinking score": lambda c, g: c.post(f"/api/thinking-score/calculate/{g}"),
    "reading status": lambda c, g: c.get(f"/api/coach/analysis-status/{g}"),
    "calculation test": lambda c, g: c.post(
        "/api/calculation-test/submit", json={"position_id": f"{g}:4", "moves": ["e4"]}),
}
every_route = pytest.mark.parametrize("ask", OTHERS.values(), ids=OTHERS.keys())


@pytest.fixture
def engine(monkeypatch):
    """The calculation test without Stockfish; `looked` is what it was shown."""
    import stockfish_service

    looked = []

    class _Engine:
        engine = None

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def grade(fen, moves, engine, verdict=None):
        looked.append(fen)
        return {"found_the_idea": True, "sound_through": 1}

    monkeypatch.setattr(stockfish_service, "StockfishEngine", _Engine)
    monkeypatch.setattr(calculation_test, "grade_line", grade)
    return SimpleNamespace(looked=looked)


@every_route
def test_another_student_is_turned_away(monkeypatch, engine, ask):
    db = _Db()
    res = ask(_client(monkeypatch, db, "ben"), GAME)
    assert (res.status_code, res.json()) == (404, {"detail": "Game not found"})
    assert engine.looked == []
    assert [name for name, coll in db._colls.items() if coll.writes] == []


@every_route
def test_a_game_that_does_not_exist_gets_the_same_answer(monkeypatch, engine, ask):
    client = _client(monkeypatch, _Db(), "ben")
    theirs, nobodys = ask(client, GAME), ask(client, "no-such-game")
    assert (theirs.status_code, theirs.json()) == (nobodys.status_code, nobodys.json())


@every_route
def test_the_student_still_gets_their_own(monkeypatch, engine, ask):
    res = ask(_client(monkeypatch, _Db(), "asha"), GAME)
    assert res.status_code == 200
    assert "error" not in res.json()


@every_route
def test_a_reviewer_is_still_let_in(monkeypatch, engine, ask):
    res = ask(_client(monkeypatch, _Db(), "rita", is_reviewer=True), GAME)
    assert res.status_code == 200


def test_the_student_s_answer_is_still_graded_and_kept(monkeypatch, engine):
    db = _Db()
    res = OTHERS["calculation test"](_client(monkeypatch, db, "asha"), GAME)
    assert res.json() == {"found_the_idea": True, "sound_through": 1}
    assert engine.looked == [FEN]
    (kept,), = db.calculation_test_attempts.writes
    assert (kept["user_id"], kept["game_id"], kept["submitted"]) == ("asha", GAME, ["e4"])


def test_a_game_id_with_a_colon_in_it_is_still_the_student_s(monkeypatch, engine):
    db = _Db()
    for name in ("games", "game_analyses"):
        db._colls[name].doc["game_id"] = "lichess:abc"
    ask = OTHERS["calculation test"]
    assert ask(_client(monkeypatch, db, "asha"), "lichess:abc").status_code == 200
    assert ask(_client(monkeypatch, db, "ben"), "lichess:abc").status_code == 404


def test_a_game_still_being_read_says_so_to_its_student_only(monkeypatch, engine):
    db = _Db()
    db._colls["game_analyses"] = _Coll()
    db.analysis_queue.doc = {"game_id": GAME, "status": "pending"}
    ask = OTHERS["reading status"]
    assert ask(_client(monkeypatch, db, "asha"), GAME).json()["status"] == "pending"
    assert ask(_client(monkeypatch, db, "ben"), GAME).status_code == 404


def test_the_old_review_does_not_turn_the_refusal_into_an_answer(monkeypatch, engine):
    """Its own error handling answers 200 to anything raised inside it."""
    db = _Db(cards=False)
    res = OTHERS["the old review"](_client(monkeypatch, db, "ben"), GAME)
    assert res.status_code == 404
    assert db.game_analyses.writes == []
