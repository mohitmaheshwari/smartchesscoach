"""The stored fork, pin and skewer counts are recomputed, safely.

2026-12-08: a pin, skewer or fork against the player counts only when the line
wins something through it. These tests hold the script that brings the stored
totals into line: all three motifs move, nothing is written without --apply,
and --undo puts back exactly what was there. No Mongo, no Stockfish.
"""
import copy
import os
import sys
from types import SimpleNamespace

import chess
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scripts import migrate_fork_promotion_recompute as job  # noqa: E402

FORK = ("3q4/k6r/8/4N3/8/8/8/4K3 b - - 0 1", "Rh8", "Qd5", ["Nf7", "Qd5", "Nxh8"])
PIN = ("4k3/7p/2n5/8/2B5/8/8/4K3 b - - 0 1", "h6", "Kd7", ["Bb5", "h5", "Bxc6+"])
SKEWER = ("k3r3/7p/2q5/8/P1B5/8/8/6K1 b - - 0 1", "h6", "Kb7", ["Bb5", "Qc7", "Bxe8"])
WINS_NOTHING = SKEWER[:3] + (["Bb5", "Qc7", "Kf2"],)


class FakeCollection:
    """The few pymongo calls the script makes, matching documents by equality."""

    def __init__(self, db, name):
        self.db, self.name, self.docs = db, name, []

    @staticmethod
    def _match(doc, query):
        for k, v in query.items():
            if isinstance(v, dict) and "$exists" in v:
                if (k in doc) != v["$exists"]:
                    return False
            elif isinstance(v, dict) and "$in" in v:
                if doc.get(k) not in v["$in"]:
                    return False
            elif k not in doc or doc[k] != v:
                return False
        return True

    def find(self, query=None, _projection=None):
        return [copy.deepcopy(d) for d in self.docs if self._match(d, query or {})]

    def find_one(self, query, _projection=None):
        return next(iter(self.find(query)), None)

    def count_documents(self, query):
        return len(self.find(query))

    def insert_one(self, doc):
        self.db.log.append(("insert", self.name))
        self.docs.append(copy.deepcopy(doc))

    def update_one(self, query, change):
        self.db.log.append(("update", self.name))
        for d in self.docs:
            if self._match(d, query):
                d.update(copy.deepcopy(change.get("$set") or {}))
                for k in change.get("$unset") or {}:
                    d.pop(k, None)
                return SimpleNamespace(matched_count=1)
        return SimpleNamespace(matched_count=0)


class FakeDb:
    def __init__(self):
        self.log, self._c = [], {}

    def __getitem__(self, name):
        return self._c.setdefault(name, FakeCollection(self, name))

    __getattr__ = __getitem__

    @property
    def undo_ids(self):
        return [n for n in self._c if n.startswith(job.UNDO_PREFIX) and self._c[n].docs]


def add_game(db, uid, gid, *cases):
    db.games.docs.append({"user_id": uid, "game_id": gid, "is_analyzed": True,
                          "user_color": "black", "date_played": "2026.11.0" + gid[-1]})
    rows = []
    for fen, played, best, line in cases:
        b = chess.Board(fen)
        b.push_san(played)
        rows.append({"move_number": 20, "move": played, "best_move": best,
                     "fen_before": fen, "fen_after": b.fen(), "cp_loss": 400,
                     "pv_after_played": list(line), "is_opponent_move": False})
    db.game_analyses.docs.append(
        {"game_id": gid, "stockfish_analysis": {"move_evaluations": rows}})


def stale():
    """What a profile looks like with totals from before the payoff rule."""
    one = lambda got: {"made_sound": 1, "made_tunnel": 0, "got": got, "got_positions": []}
    return {"fork": one(9), "pin": one(40), "skewer": one(50),
            "discovered": one(7), "loose": one(8)}


def profile(_id, uid, **extra):
    return {"_id": _id, "user_id": uid, "rating": 900, "motif_profile": stale(), **extra}


@pytest.fixture
def db():
    d = FakeDb()
    add_game(d, "u1", "g1", FORK, PIN, SKEWER, WINS_NOTHING)
    d.player_profiles.docs.append(profile("p1", "u1", motif_recognition={"by_game": {
        "g1": {"date": "2026.11.01", "av": {"fork": 99, "pin": 99, "skewer": 99, "loose": 4},
               "fo": {"fork": 99, "pin": 99, "skewer": 99, "loose": 3}}}}))
    return d


def snapshot(db):
    return copy.deepcopy({n: c.docs for n, c in db._c.items() if c.docs})


def row(db, _id="p1"):
    return db.player_profiles.find_one({"_id": _id})


def test_fork_pin_and_skewer_are_all_recomputed(db):
    assert job.main(["--apply"], db) == 0
    got = {m: v["got"] for m, v in row(db)["motif_profile"].items()}
    # The skewer that wins nothing is gone; the three that win are kept.
    assert {m: got[m] for m in ("fork", "pin", "skewer")} == {"fork": 1, "pin": 1, "skewer": 1}
    for m in ("fork", "pin", "skewer"):
        ok, bad, _ = job.legality(row(db)["motif_profile"], only=m)
        assert (ok, bad) == (1, 0)


def test_the_per_game_stores_are_recomputed_for_all_three(db):
    job.main(["--apply"], db)
    g1 = row(db)["motif_recognition"]["by_game"]["g1"]
    for bucket in ("av", "fo"):
        assert all(g1[bucket][m] < 99 for m in ("fork", "pin", "skewer"))
        assert g1[bucket]["loose"] == {"av": 4, "fo": 3}[bucket]
    assert g1["date"] == "2026.11.01"
    faced = row(db)["motif_anticipation"]["by_game"]["g1"]["faced"]
    assert {"fork", "pin", "skewer"} <= set(faced)


def test_other_motifs_and_other_fields_are_untouched(db):
    job.main(["--apply"], db)
    for m in ("discovered", "loose"):
        assert row(db)["motif_profile"][m] == stale()[m]
    assert row(db)["rating"] == 900


@pytest.mark.parametrize("only", ["fork", "pin", "skewer"])
def test_one_motif_can_be_recomputed_alone(db, only):
    job.main(["--apply", "--motifs", only], db)
    for m in ("fork", "pin", "skewer"):
        assert (row(db)["motif_profile"][m] == stale()[m]) == (m != only)


@pytest.mark.parametrize("args", [[], ["--user", "u1"], ["--limit", "1"], ["--verify"]])
def test_without_apply_nothing_is_written(db, args):
    before = snapshot(db)
    job.main(args, db)
    assert db.log == []
    assert snapshot(db) == before


def test_apply_copies_only_the_changed_rows_before_writing_and_prints_the_id(db, capsys):
    add_game(db, "u2", "g2", FORK)
    db.player_profiles.docs.append({"_id": "p2", "user_id": "u2"})
    job.main(["--apply", "--user", "u2"], db)     # u2 is now right
    first = db.undo_ids[0]
    db[first].docs.clear()
    db.log.clear()
    capsys.readouterr()

    original = row(db)
    assert job.main(["--apply"], db) == 0
    (undo_id,) = db.undo_ids
    assert [c["_id"] for c in db[undo_id].docs] == ["p1"]
    assert db[undo_id].docs[0]["before"] == job.stores_of(original)
    assert db.log == [("insert", undo_id), ("update", "player_profiles")]
    assert f"UNDO ID: {undo_id}" in capsys.readouterr().out


def test_nothing_is_written_when_the_copy_fails(db, monkeypatch):
    monkeypatch.setattr(FakeCollection, "insert_one", lambda self, doc: None)
    original = row(db)
    with pytest.raises(job.CopyFailed):
        job.main(["--apply"], db)
    assert row(db) == original


def test_a_second_run_finds_nothing_to_do(db):
    assert job.main(["--verify"], db) == 1
    job.main(["--apply"], db)
    assert job.main(["--verify"], db) == 0


def test_undo_puts_back_exactly_what_was_there(db):
    original = row(db)
    assert "motif_anticipation" not in original       # a field the run creates
    job.main(["--apply"], db)
    assert row(db) != original
    (undo_id,) = db.undo_ids
    assert job.main(["--undo", undo_id, "--apply"], db) == 0
    assert row(db) == original
    assert job.main(["--undo", undo_id, "--apply"], db) == 0      # and again: fine
    assert row(db) == original


def test_undo_without_apply_writes_nothing(db):
    job.main(["--apply"], db)
    (undo_id,) = db.undo_ids
    before = snapshot(db)
    db.log.clear()
    assert job.main(["--undo", undo_id], db) == 0
    assert db.log == [] and snapshot(db) == before


def test_undo_leaves_a_row_that_changed_since_unless_forced(db):
    original = row(db)
    job.main(["--apply"], db)
    (undo_id,) = db.undo_ids
    db.player_profiles.docs[0]["motif_profile"]["fork"]["got"] += 1
    later = row(db)
    assert job.main(["--undo", undo_id, "--apply"], db) == 1
    assert row(db) == later
    assert job.main(["--undo", undo_id, "--apply", "--force"], db) == 0
    assert row(db) == original


@pytest.mark.parametrize("bad", ["player_profiles", "games", job.UNDO_PREFIX + "20200101_000000"])
def test_undo_refuses_anything_that_is_not_its_own_copy(db, bad):
    with pytest.raises(ValueError):
        job.main(["--undo", bad, "--apply"], db)
    assert db.log == []


def test_a_row_the_worker_wrote_mid_run_is_never_overwritten(db):
    stale_read = job.stores_of(row(db))
    db.player_profiles.docs[0]["motif_profile"]["loose"]["got"] = 99
    now_ = row(db)
    _id, written, skipped = job.apply_changes(db, [
        {"_id": "p1", "user_id": "u1", "before": stale_read, "after": stale_read}], say=lambda *_: None)
    assert (len(written), len(skipped)) == (0, 1)
    assert row(db) == now_


def test_a_row_written_while_the_run_was_reading_is_worked_out_again(db):
    changes = [{"_id": "p1", "user_id": "u1", "before": job.stores_of(row(db)),
                "after": job.project(row(db), job.recompute_user(db, "u1")[:3])}]
    db.player_profiles.docs[0]["motif_profile"]["loose"]["got"] = 99
    (fresh,) = job.refresh(db, changes)
    assert fresh["before"] == job.stores_of(row(db))
    assert fresh["after"]["motif_profile"]["loose"]["got"] == 99
    assert fresh["after"]["motif_profile"]["skewer"]["got"] == 1


def test_two_rows_for_one_player_each_keep_their_own_other_motifs(db):
    second = profile("p1b", "u1")
    second["motif_profile"]["loose"]["got"] = 77
    db.player_profiles.docs.append(second)
    job.main(["--apply"], db)
    assert row(db)["motif_profile"]["loose"]["got"] == 8
    assert row(db, "p1b")["motif_profile"]["loose"]["got"] == 77
    assert row(db, "p1b")["motif_profile"]["skewer"]["got"] == 1


def test_a_variant_game_counts_for_nothing_and_is_named(db, capsys):
    db.games.docs[0]["pgn"] = '[Variant "Chess960"]\n\n1. e4 *'
    add_game(db, "u1", "g2", FORK)
    assert job.main(["--apply"], db) == 0
    got = {m: v["got"] for m, v in row(db)["motif_profile"].items()}
    assert {m: got[m] for m in ("fork", "pin", "skewer")} == {"fork": 1, "pin": 0, "skewer": 0}
    g1 = row(db)["motif_recognition"]["by_game"]["g1"]
    assert all(g1[b][m] == 0 for b in ("av", "fo") for m in ("fork", "pin", "skewer"))
    assert g1["av"]["loose"] == 4
    assert "not standard chess: game=g1" in capsys.readouterr().out


def test_an_illegal_answer_stops_the_run_and_is_named(db, capsys, monkeypatch):
    real = job.compute_game_motifs

    def broken(*a, **k):
        out = real(*a, **k)
        for p in out["fork"]["got_positions"]:
            p["solution"] = "O-O-O"
        return out

    monkeypatch.setattr(job, "compute_game_motifs", broken)
    assert job.main(["--apply"], db) == 1
    out = capsys.readouterr().out
    assert "ILLEGAL fork: game=g1 move=20" in out
    assert FORK[0] in out and "STOP" in out
    assert db.log == []


def test_a_player_with_no_analysed_games_is_left_alone(db):
    db.player_profiles.docs.append(profile("p9", "nobody"))
    job.main(["--apply"], db)
    assert row(db, "p9") == profile("p9", "nobody")


def test_games_are_read_in_the_order_they_were_played():
    dotted, iso = {"date_played": "2026.05.01", "game_id": "a"}, {"date_played": "2026-06-01T09:00:00", "game_id": "b"}
    assert sorted([iso, dotted], key=job._sort_key) == [dotted, iso]


@pytest.mark.parametrize("args", [["--motifs", "loose"], ["--verify", "--apply"], ["--force"]])
def test_bad_arguments_are_refused(db, args):
    with pytest.raises(SystemExit):
        job.main(args, db)
    assert db.log == []
