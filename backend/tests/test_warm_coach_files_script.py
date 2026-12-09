"""The pre-warm script's own logic, tested without touching a database.

`build_and_store` is the product's builder and is already exercised in
production. What is new and therefore untested is this script's own
reasoning: who counts as eligible, what `--limit` does, whether a build that
silently leaves the version unchanged is caught, and whether `--verify`
refuses while anyone is stale.

That reasoning decides whether 47 students see a loading screen on their
first visit to /learn, and it would otherwise only ever be exercised by
running it against production once. So it is tested here instead.

The stub below implements exactly the four calls the script makes against
Mongo, and no more.
"""
import asyncio
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))
sys.path.insert(0, str(BACKEND / "scripts"))

from services import player_coach_file as pcf  # noqa: E402
import warm_coach_files_before_opening_learn as warm  # noqa: E402

CURRENT = pcf.SCHEMA_VERSION


class _Cursor:
    def __init__(self, rows):
        self._rows = list(rows)

    def __aiter__(self):
        async def gen():
            for r in self._rows:
                yield r
        return gen()


class _Coll:
    def __init__(self, rows):
        self.rows = list(rows)

    def find(self, *_a, **_k):
        return _Cursor(self.rows)

    async def find_one(self, query, *_a, **_k):
        for r in self.rows:
            if r.get("user_id") == query.get("user_id"):
                return r
        return None

    async def distinct(self, _field, query=None):
        return [r["user_id"] for r in self.rows if r.get("is_analyzed")]


class _DB:
    """accounts: list of user_id. analysed: which of them have a game.
    files: {user_id: schema_version}."""

    def __init__(self, accounts, analysed, files):
        self.users = _Coll([{"user_id": u} for u in accounts])
        self.games = _Coll([{"user_id": u, "is_analyzed": True}
                            for u in analysed])
        self._files = _Coll([{"user_id": u, "schema_version": v,
                              "habit": {"label": "Keeping your pieces safe"}}
                             for u, v in files.items()])

    def __getitem__(self, name):
        assert name == warm.COLLECTION, name
        return self._files


def _db():
    return _DB(
        accounts=["a", "b", "c", "d", "e"],
        analysed=["a", "b", "c", "d"],          # "e" has nothing to read
        files={"a": CURRENT, "b": 5, "c": 8},   # "d" has no file
    )


# --------------------------------------------------------------------------
# who is eligible
# --------------------------------------------------------------------------

def test_population_splits_by_what_the_student_would_see():
    stale, missing, current, no_games, _ = asyncio.run(
        warm._population(_db()))
    assert stale == ["b", "c"]
    assert missing == ["d"]
    assert current == ["a"]
    assert no_games == ["e"]


def test_an_account_with_no_analysed_game_is_never_built():
    """A file built from zero games is a current-version EMPTY page, which is
    worse than the honest 'building' state it would replace."""
    _, missing, _, no_games, _ = asyncio.run(warm._population(_db()))
    assert "e" not in missing
    assert no_games == ["e"]


def test_only_user_restricts_the_population():
    stale, missing, current, _, _ = asyncio.run(
        warm._population(_db(), only_user="b"))
    assert (stale, missing, current) == (["b"], [], [])


# --------------------------------------------------------------------------
# --verify is a gate, so it has to refuse
# --------------------------------------------------------------------------

def test_verify_refuses_while_anyone_is_stale():
    assert asyncio.run(warm.cmd_verify(_db())) == 1


def test_verify_passes_once_everyone_eligible_is_current():
    db = _DB(accounts=["a", "e"], analysed=["a"], files={"a": CURRENT})
    assert asyncio.run(warm.cmd_verify(db)) == 0, (
        "the 63 accounts with no analysed game must not hold the gate shut "
        "for ever -- a verify that can never pass is not a gate")


def test_dry_run_writes_nothing_and_always_succeeds():
    assert asyncio.run(warm.cmd_dry_run(_db(), None, None)) == 0


# --------------------------------------------------------------------------
# --apply
# --------------------------------------------------------------------------

@pytest.fixture
def built(monkeypatch):
    """Record who was built, and move them to the current version."""
    calls = []

    async def fake_build(db, user_id):
        calls.append(user_id)
        for row in db[warm.COLLECTION].rows:
            if row["user_id"] == user_id:
                row["schema_version"] = CURRENT
                return {}
        db[warm.COLLECTION].rows.append(
            {"user_id": user_id, "schema_version": CURRENT,
             "habit": {"label": "Keeping your pieces safe"}})
        return {}

    monkeypatch.setattr(pcf, "build_and_store", fake_build)
    return calls


def test_apply_builds_the_stale_and_the_missing(built):
    db = _db()
    assert asyncio.run(warm.cmd_apply(db, None, None)) == 0
    assert sorted(built) == ["b", "c", "d"]
    assert "a" not in built, "an account already current must not be rebuilt"
    assert "e" not in built


def test_limit_runs_a_batch_and_leaves_the_rest(built):
    db = _db()
    assert asyncio.run(warm.cmd_apply(db, 2, None)) == 0
    assert len(built) == 2
    # the untouched one is still outstanding, so a re-run picks it up
    stale, missing, _, _, _ = asyncio.run(warm._population(db))
    assert len(stale) + len(missing) == 1


def test_re_running_apply_is_a_no_op(built):
    db = _db()
    asyncio.run(warm.cmd_apply(db, None, None))
    built.clear()
    assert asyncio.run(warm.cmd_apply(db, None, None)) == 0
    assert built == [], "a second run must not rebuild anything"


def test_a_build_that_leaves_the_version_unchanged_is_a_failure(monkeypatch):
    """The failure that would otherwise be invisible.

    `build_and_store` returning without raising is not proof the file moved.
    If it did not, the student still sees a building screen -- so the script
    reads the version back and reports non-zero rather than 'built 3'.
    """
    async def silent_noop(_db, _user_id):
        return {}

    monkeypatch.setattr(pcf, "build_and_store", silent_noop)
    assert asyncio.run(warm.cmd_apply(_db(), None, None)) == 1


def test_a_raising_build_is_counted_and_does_not_stop_the_batch(monkeypatch):
    attempted = []

    async def explode_on_c(db, user_id):
        attempted.append(user_id)
        if user_id == "c":
            raise RuntimeError("engine unavailable")
        for row in db[warm.COLLECTION].rows:
            if row["user_id"] == user_id:
                row["schema_version"] = CURRENT
                return {}
        db[warm.COLLECTION].rows.append(
            {"user_id": user_id, "schema_version": CURRENT, "habit": {}})
        return {}

    monkeypatch.setattr(pcf, "build_and_store", explode_on_c)
    assert asyncio.run(warm.cmd_apply(_db(), None, None)) == 1
    assert attempted == ["b", "c", "d"], "one bad account must not end the run"
