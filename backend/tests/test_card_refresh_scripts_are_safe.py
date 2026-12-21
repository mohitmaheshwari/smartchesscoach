"""The two scripts that rewrite saved review cards must be safe to run.

Both called the card builder with its defaults, and two defaults are ON: count
the lesson as shown to the student, and replace the game's event log. Both also
left `game_teaching_plan` behind, a plan that quotes the cards it was made from.

These run the scripts themselves against a pretend database and a pretend
builder: no network, no engine, no real rows.
"""
from __future__ import annotations

import asyncio
import importlib
import sys

import pytest

from services import game_decryption_v5_service as v5

CARDS = [{"move_number": 1, "move_san": "e4", "caption": "new words"}]
PLAN = {"formula_id": "f", "plan": {"chapters": [{"event_id": "new"}]}}


class _Cursor:
    def __init__(self, rows):
        self.rows = rows

    def sort(self, *_a):
        return self

    def limit(self, n):
        self.rows = self.rows[:n]
        return self

    async def to_list(self, _n):
        return list(self.rows)

    async def _each(self):
        for row in self.rows:
            yield row

    def __aiter__(self):
        return self._each()


class _Collection:
    def __init__(self, rows):
        self.rows, self.writes = rows, []

    def find(self, *_a, **_k):
        return _Cursor(self.rows)

    async def find_one(self, *_a, **_k):
        return dict(self.rows[0])

    async def count_documents(self, _q):
        return len(self.rows)

    async def update_one(self, query, update, **_k):
        self.writes.append((query, update))


class _Db:
    def __init__(self):
        self.games = _Collection([{
            "game_id": "g1", "user_id": "u1", "pgn": "1. e4 *",
            "user_color": "white"}])
        self.game_analyses = _Collection([{
            "game_id": "g1", "user_id": "u1", "decryption_v5_version": 1,
            "decryption_v5_data": [{"caption": "old words"}],
            "game_teaching_plan": {"plan": "old"},
            "stockfish_analysis": {"move_evaluations": [{"move": "e4"}]}}])


class _Client:
    def __init__(self, db):
        self.db = db

    def __getitem__(self, _name):
        return self.db

    def close(self):
        pass


def _run(monkeypatch, script, *argv, cards=CARDS, plan=PLAN):
    """Run one script's own main() and return (database, builder's arguments)."""
    module = importlib.import_module(f"scripts.{script}")
    db, seen = _Db(), {}

    async def builder(*_args, **kwargs):
        seen.update(kwargs)
        if plan:
            kwargs["game_teaching_plan_output"].update(plan)
        return cards

    monkeypatch.setattr(v5, "generate_game_decryption_v5", builder)
    monkeypatch.setattr(module, "AsyncIOMotorClient", lambda *_a: _Client(db))
    monkeypatch.setattr(sys, "argv", [script, *argv])
    if script == "batch_v5_regen":
        from argparse import Namespace
        asyncio.run(module.main(Namespace(
            limit=0, user_id=None, dry_run="--dry-run" in argv, force_all=False)))
    else:
        asyncio.run(module.main())
    return db, seen


SCRIPTS = ["batch_v5_regen", "regen_v5_decryption"]


@pytest.mark.parametrize("script", SCRIPTS)
def test_no_learning_is_written_and_no_model_is_asked(monkeypatch, script):
    _db, seen = _run(monkeypatch, script)
    assert seen["persist_learning_side_effects"] is False
    assert seen["allow_llm_polish"] is False
    assert seen["game_id"] == "g1"


@pytest.mark.parametrize("script", SCRIPTS)
def test_the_plan_is_rebuilt_with_the_cards(monkeypatch, script):
    db, _seen = _run(monkeypatch, script)
    (_query, update), = db.game_analyses.writes
    assert update["$set"]["decryption_v5_data"] == CARDS
    assert update["$set"]["decryption_v5_version"] == v5.V5_COACHING_VERSION
    assert update["$set"]["game_teaching_plan"] == PLAN
    assert "$unset" not in update


@pytest.mark.parametrize("script", SCRIPTS)
def test_an_old_plan_never_stays_beside_new_cards(monkeypatch, script):
    db, _seen = _run(monkeypatch, script, plan=None)
    (_query, update), = db.game_analyses.writes
    assert "game_teaching_plan" in update["$unset"]
    assert "game_teaching_plan" not in update["$set"]


@pytest.mark.parametrize("script", SCRIPTS)
def test_no_cards_back_keeps_the_old_ones(monkeypatch, script):
    db, _seen = _run(monkeypatch, script, cards=[])
    assert db.game_analyses.writes == []


@pytest.mark.parametrize("script", SCRIPTS)
def test_a_dry_run_writes_nothing(monkeypatch, script):
    db, _seen = _run(monkeypatch, script, "--dry-run")
    assert db.game_analyses.writes == []
