"""A review that is being built always ends: in cards, or in plain words.

Every deploy restarts the backend. A restart in the middle of a build left a
"generating" mark with nobody working, and the student saw "your coach is
going through every move" for ever.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

import routes.coach as coach
import routes.games as games_route
from services import game_decryption_v5_service as v5
from services import review_build

NOW = v5.V5_COACHING_VERSION
OLD_CARDS = [{"move_number": 4, "move_san": "Nd4", "is_user_move": True,
              "caption": "old words", "severity": "good"}]
NEW_CARDS = [{**OLD_CARDS[0], "caption": "new words"}]


def _dig(row, path):
    for part in path.split("."):
        row = row.get(part) if isinstance(row, dict) else None
    return row


class _Rows(list):
    def sort(self, *_a, **_k):
        return self

    limit = sort

    async def to_list(self, length=None):
        return list(self)


class _Coll:
    """Just the Mongo rules the claim rests on: None matches a missing field,
    a dotted name looks inside, and finding and changing a row is one step."""

    def __init__(self, *rows):
        self.rows = [dict(r) for r in rows]

    def _hit(self, query):
        return next((r for r in self.rows if all(
            _dig(r, k) == v for k, v in query.items() if not isinstance(v, dict))), None)

    async def find_one(self, query, projection=None, *_a, **_k):
        await asyncio.sleep(0)
        row = self._hit(query)
        keep = {k for k, v in (projection or {}).items() if v == 1}
        return row and {k: v for k, v in row.items() if not keep or k in keep}

    def find(self, *_a, **_k):
        return _Rows(self.rows)

    async def count_documents(self, *_a, **_k):
        return 0

    async def update_one(self, query, update, upsert=False, **_k):
        await asyncio.sleep(0)
        row = self._hit(query)
        assert not set(update.get("$set", {})) & set(update.get("$unset", {}))
        if row is None and upsert:
            row = dict(query)
            self.rows.append(row)
        if row is None:
            return SimpleNamespace(modified_count=0, matched_count=0)
        row.update(update.get("$set", {}))
        for key in update.get("$unset", {}):
            row.pop(key, None)
        return SimpleNamespace(modified_count=1, matched_count=1)

    async def insert_one(self, doc):
        self.rows.append(dict(doc))


class _Db:
    def __init__(self, **colls):
        self._colls = colls

    def __getattr__(self, name):
        return self._colls.setdefault(name, _Coll())

    __getitem__ = __getattr__


@pytest.fixture
def game(monkeypatch):
    """An old game, and a builder that can be told to fail or to wait."""
    db = _Db(
        games=_Coll({"game_id": "g1", "user_id": "asha", "pgn": "1. e4 *", "user_color": "white"}),
        game_analyses=_Coll({
            "game_id": "g1", "user_id": "asha", "decryption_v5_version": NOW - 1,
            "decryption_v5_data": OLD_CARDS, "game_teaching_plan": {"plan": "old"},
            "stockfish_analysis": {"move_evaluations": []}}))
    ctl = SimpleNamespace(db=db, row=db.game_analyses.rows[0], builds=0, gives=NEW_CARDS, gate=None)

    async def builder(*_a, **_k):
        ctl.builds += 1
        gives, gate = ctl.gives, ctl.gate
        if gate:
            await gate.wait()
        if isinstance(gives, Exception):
            raise gives
        return gives

    async def open_page(**kwargs):
        return await coach.get_game_decryption_v5(
            "g1", review_variant=None,
            user=SimpleNamespace(user_id="asha", is_reviewer=False, role=None), **kwargs)

    async def settle():
        await asyncio.gather(*review_build._running)

    monkeypatch.setattr(v5, "generate_game_decryption_v5", builder)
    monkeypatch.setattr(coach, "db", db)
    ctl.open, ctl.settle = open_page, settle
    return ctl


def _claimed(minutes_ago, **extra):
    then = datetime.now(timezone.utc) - timedelta(minutes=minutes_ago)
    return {"token": "somebody", "version": NOW, "tries": 1, "started_at": then.isoformat(), **extra}


def _shown(answer):
    return "old words" in str(answer) or "new words" in str(answer)


def test_the_old_cards_stay_saved_but_are_not_shown_while_building(game):
    async def go():
        game.gate = asyncio.Event()
        first, waiting = await game.open(), await game.open()
        during = dict(game.row)
        game.gate.set()
        await game.settle()
        return first, waiting, during

    first, waiting, during = asyncio.run(go())
    assert first["status"] == waiting["status"] == "generating"
    assert not _shown(first) and not _shown(waiting)
    assert during["decryption_v5_data"] == OLD_CARDS
    assert during["game_teaching_plan"] == {"plan": "old"}
    assert not review_build.cards_are_current(during)
    assert game.row["decryption_v5_data"] == NEW_CARDS
    assert review_build.cards_are_current(game.row)
    assert "game_teaching_plan" not in game.row      # it quoted the old cards
    assert review_build.BUILD not in game.row


def test_two_opens_together_start_one_build(game):
    async def go():
        answers = await asyncio.gather(*(game.open() for _ in range(4)))
        await game.settle()
        return answers

    assert {a["status"] for a in asyncio.run(go())} == {"generating"}
    assert game.builds == 1


def test_a_stuck_game_from_before_this_rule_heals_when_opened(game):
    """The old mark: no time, and the cards already cleared."""
    del game.row["decryption_v5_data"]
    game.row["decryption_v5_generating"] = True

    async def go():
        await game.open()
        await game.settle()
        return await game.open()

    assert "new words" in str(asyncio.run(go()))
    assert "decryption_v5_generating" not in game.row


@pytest.mark.parametrize("build, builds", [
    (_claimed(1), 0),                                  # somebody is working
    (_claimed(10), 1),                                 # a restart killed it
    (_claimed(1, version=NOW - 1), 1),                 # the deploy that brought this version
    ({"token": "x", "version": NOW, "tries": 1}, 1),   # no time
])
def test_a_claim_lives_only_so_long(game, build, builds):
    game.row[review_build.BUILD] = build

    async def go():
        answer = await game.open()
        await game.settle()
        return answer

    assert asyncio.run(go())["status"] == "generating"
    assert game.builds == builds


def test_an_overtaken_build_changes_nothing(game):
    async def go():
        game.gate, game.gives = asyncio.Event(), [{**NEW_CARDS[0], "caption": "slow words"}]
        await game.open()
        await asyncio.sleep(0.01)
        slow = game.gate
        game.row[review_build.BUILD]["started_at"] = _claimed(10)["started_at"]
        game.gate, game.gives = None, NEW_CARDS
        await game.open()
        await asyncio.sleep(0.05)
        assert game.row["decryption_v5_data"] == NEW_CARDS
        slow.set()
        await game.settle()

    asyncio.run(go())
    assert game.builds == 2
    assert game.row["decryption_v5_data"] == NEW_CARDS


@pytest.mark.parametrize("gives", [[], RuntimeError("boom")])
def test_a_failure_is_said_once_and_only_the_student_tries_again(game, gives):
    async def go():
        game.gives = gives
        await game.open()
        await game.settle()
        waiting = [await game.open() for _ in range(5)]
        assert game.builds == 1
        game.gives = NEW_CARDS
        again = await game.open(try_again=True)
        await game.settle()
        return waiting, again, await game.open()

    waiting, again, done = asyncio.run(go())
    for answer in waiting:
        assert answer["status"] == "failed" and answer["error"] == review_build.FAILED_WORDS
        assert not _shown(answer)
    assert again["status"] == "generating"
    assert "new words" in str(done)
    assert review_build.FAILED not in game.row


def test_the_next_card_version_tries_a_failed_game_again(game):
    game.row[review_build.FAILED] = {"version": NOW - 1}
    assert asyncio.run(game.open())["status"] == "generating"


def test_a_build_that_keeps_dying_stops(game):
    """It may be what is taking the server down."""
    game.row[review_build.BUILD] = _claimed(10, tries=review_build.MOST_TRIES)
    assert asyncio.run(game.open())["status"] == "failed"
    assert asyncio.run(game.open())["status"] == "failed"
    assert game.builds == 0


def test_a_game_that_gives_no_plan_is_not_built_for_ever(game, monkeypatch):
    from services import game_review_contracts as contracts

    real = contracts.personalized_game_review_access
    monkeypatch.setattr(contracts, "personalized_game_review_access",
                        lambda doc, *a: _Enabled(real(doc, *a)))

    async def go():
        await game.open()
        await game.settle()
        return await game.open()

    assert "new words" in str(asyncio.run(go()))
    assert game.builds == 1


class _Enabled:
    def __init__(self, access):
        self._access = access

    enabled = True

    def __getattr__(self, name):
        return getattr(self._access, name)


def test_a_new_engine_analysis_ends_a_build_made_from_the_old_one():
    """The worker writes these fields with the analysis it saves."""
    import pathlib

    source = (pathlib.Path(__file__).parents[1] / "analysis_worker.py").read_text(encoding="utf-8")
    for field in (review_build.BUILD, review_build.FAILED, review_build.PLAN_TRIED):
        assert f'"{field}": None' in source


def test_the_story_is_not_told_from_cards_being_replaced(game, monkeypatch):
    monkeypatch.setattr(games_route, "db", game.db)
    game.row[review_build.BUILD] = _claimed(1)
    review = asyncio.run(games_route.get_game_coach_review(
        "g1", user=SimpleNamespace(user_id="asha", is_reviewer=False)))
    assert "story" not in review and "old words" not in str(review)
