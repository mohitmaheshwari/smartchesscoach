"""No variant game reaches Home 2, Home 3 or the day plan, whatever was stored.

Tester, 14 Dec: Home 3's FIX card ("Find the better move in one of your
games") opened a Racing Kings game, coached as chess ("1.Be3??"). The one rule
is services/standard_chess; these check every stored thing that holds a game
id is read through it again.
"""
import asyncio

from services import daily_plan
from services import player_coach_file as pcf
from services.standard_chess import variant_ids

# Newest game: Racing Kings. Its pgn has no Variant header; only the label says it.
RACING = {"game_id": "rk", "opening": "Racing Kings - None", "pgn": "1. Be3 Rg8 *"}
CHESS = {"game_id": "g1", "opening": "Italian Game", "pgn": "1. e4 e5 *"}


class _Found:
    def __init__(self, rows):
        self.rows = rows

    async def to_list(self, _n=None):
        return list(self.rows)


class _Games:
    def __init__(self, rows):
        self.rows = rows

    def find(self, query, _proj=None):
        ids = set(query["game_id"]["$in"])
        return _Found([r for r in self.rows if r["game_id"] in ids])


class _Plans:
    def __init__(self):
        self.sets = []

    async def update_one(self, query, update, upsert=False):
        self.sets.append((query, update))


class _Db(dict):
    def __init__(self):
        super().__init__(daily_plans=_Plans())
        self.games = _Games([RACING, CHESS])

    def __getattr__(self, name):
        return self[name]


def _step():
    return {"key": "habit:piece", "title": "Leaving a piece where it can be taken", "this_week": True,
            "review_url": "/game/rk?move=1",
            "work": {"find": [{"ref": "rk:1", "game_id": "rk", "move_number": 1, "url": "/game/rk?move=1"},
                              {"ref": "g1:9", "game_id": "g1", "move_number": 9, "url": "/game/g1?move=9"}],
                     "play": [{"ref": "rk:1", "fen": "x", "user_color": "white", "source_game_id": "rk"},
                              {"ref": "g1:9", "fen": "y", "user_color": "white", "source_game_id": "g1"}]}}


def test_the_label_alone_marks_a_variant():
    assert asyncio.run(variant_ids(_Db(), ["rk", "g1", None])) == {"rk"}


def test_the_served_file_has_no_variant_moment_link_or_last_game():
    out = {"plan": {"steps": [_step()]}, "last_game": {"game_id": "rk"}}
    clean = asyncio.run(pcf.without_variant_games(_Db(), out))
    step = clean["plan"]["steps"][0]
    assert [i["game_id"] for i in step["work"]["find"]] == ["g1"]
    assert [i["source_game_id"] for i in step["work"]["play"]] == ["g1"]
    assert step["review_url"] is None and clean["last_game"] is None
    # The FIX card is picked from the served file: it opens the chess game.
    fix = daily_plan.pick_fix(clean, {"done": {}})
    assert fix["url"] == "/game/g1?move=9"
    # The stored file was not changed.
    assert out["plan"]["steps"][0]["work"]["find"][0]["game_id"] == "rk"


def test_a_stored_day_with_a_variant_fix_gets_a_new_fix_and_keeps_the_rest():
    db = _Db()
    file = asyncio.run(pcf.without_variant_games(db, {"plan": {"steps": [_step()]}}))
    doc = {"day": "2026-12-14", "tasks": [
        {"id": "fix:find:rk:1", "slot": "fix", "kind": "fix", "url": "/game/rk?move=1"},
        {"id": "theme:fork", "slot": "new", "url": "/training/theme/theme-fork"},
        {"id": "play:coach", "slot": "play", "url": "/play-with-coach"},
    ]}
    got = asyncio.run(daily_plan._without_variant_tasks(db, "u1", doc, file, {"done": {}}, store=True))
    # In the FIX's own place, first.
    assert [t["id"] for t in got["tasks"]] == ["fix:find:g1:9", "theme:fork", "play:coach"]
    assert db.daily_plans.sets, "the corrected day is stored, so the tick lands on it"
    # Nothing to change: nothing written.
    db2 = _Db()
    same = asyncio.run(daily_plan._without_variant_tasks(db2, "u1", got, file, {"done": {}}, store=True))
    assert same is got and not db2.daily_plans.sets


def test_view_as_writes_nothing():
    db = _Db()
    file = asyncio.run(pcf.without_variant_games(db, {"plan": {"steps": [_step()]}}))
    doc = {"day": "2026-12-14", "tasks": [{"id": "fix:find:rk:1", "slot": "fix", "url": "/game/rk?move=1"}]}
    got = asyncio.run(daily_plan._without_variant_tasks(db, "u1", doc, file, {"done": {}}, store=False))
    assert [t["id"] for t in got["tasks"]] == ["fix:find:g1:9"] and not db.daily_plans.sets
