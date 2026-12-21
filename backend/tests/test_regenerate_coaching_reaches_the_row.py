"""POST /games/{id}/regenerate-coaching must reach the real analysis row.

It wrote to `game_analysis` (no such collection), so matched_count was 0 and
the endpoint answered 404 every time. Now it marks the saved cards out of
date in `game_analyses`, keeps them until new ones are saved, and clears a
failed build. Fake database; no Mongo.
"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

import routes.games as games_route  # noqa: E402
from services import review_build  # noqa: E402
from services.review_build import cards_are_current  # noqa: E402
from services.game_decryption_v5_service import V5_COACHING_VERSION  # noqa: E402


class _Col:
    def __init__(self, rows):
        self.rows = rows

    async def find_one(self, q, proj=None):
        return next((dict(r) for r in self.rows if all(r.get(k) == v for k, v in q.items())), None)

    async def update_one(self, q, upd):
        for r in self.rows:
            if all(r.get(k) == v for k, v in q.items()):
                r.update(upd.get("$set", {}))
                for k in upd.get("$unset", {}):
                    r.pop(k, None)
                return SimpleNamespace(matched_count=1, modified_count=1)
        return SimpleNamespace(matched_count=0, modified_count=0)


class _Db:
    def __init__(self, analyses):
        self.games = _Col([{"game_id": "g1", "user_id": "u1"}])
        self.game_analyses = _Col(analyses)

    @property
    def game_analysis(self):
        raise AssertionError("game_analysis is not a collection; the rows are in game_analyses")


USER = SimpleNamespace(user_id="u1", is_reviewer=False)


def _run(db, monkeypatch, game_id="g1"):
    monkeypatch.setattr(games_route, "db", db)
    return asyncio.run(games_route.regenerate_coaching(game_id, user=USER))


def test_it_marks_the_cards_out_of_date_and_keeps_them(monkeypatch):
    row = {"game_id": "g1", "decryption_v5_data": [{"move_san": "e4"}],
           "decryption_v5_version": V5_COACHING_VERSION,
           review_build.FAILED: {"version": V5_COACHING_VERSION}}
    assert cards_are_current(row)
    out = _run(_Db([row]), monkeypatch)
    assert out["success"] is True
    assert row["decryption_v5_data"] == [{"move_san": "e4"}]     # kept until replaced
    assert not cards_are_current(row)                          # the page builds again
    assert review_build.FAILED not in row                      # and is allowed to


def test_no_analysis_row_is_still_404(monkeypatch):
    with pytest.raises(HTTPException) as e:
        _run(_Db([]), monkeypatch)
    assert e.value.status_code == 404


def test_someone_elses_game_is_404(monkeypatch):
    db = _Db([{"game_id": "g1"}])
    db.games = _Col([{"game_id": "g1", "user_id": "someone_else"}])
    with pytest.raises(HTTPException) as e:
        _run(db, monkeypatch)
    assert e.value.status_code == 404
