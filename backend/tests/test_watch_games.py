"""The Watch page: recent games with their state and ETA, and old sessions remade on a press.

Mohit, 2026-12-09: "i need an option to see games watch with coach directly on site with ETA".
"""
import asyncio
from datetime import datetime, timedelta, timezone

import pytest

from routes import coach_watch as r
from services.watch_session import SCHEMA_VERSION
from services.watch_session import progress as p

NOW = datetime(2026, 12, 9, 5, 0, tzinfo=timezone.utc)
SPEED = {"position": 0.25, "stop": 8.0}
PGN = "1. e4 e5 2. Nf3 Nc6 3. Bb5 a6 {a comment} 4. Ba4 Nf6 5. O-O Be7 6. Re1 b5 7. Bb3 d6 8. c3 O-O 1-0"


def _match(doc, q):
    for k, v in q.items():
        if isinstance(v, dict) and "$in" in v:
            if doc.get(k) not in v["$in"]:
                return False
        elif isinstance(v, dict) and "$nin" in v:
            if doc.get(k) in v["$nin"]:
                return False
        elif not isinstance(v, dict) and doc.get(k) != v:
            return False
    return True


class _Cursor:
    def __init__(self, docs): self.docs = docs
    def sort(self, *a, **k): return self
    def limit(self, n): self.docs = self.docs[:n]; return self
    async def to_list(self, n): return list(self.docs[:n])
    def __aiter__(self):
        self._it = iter(self.docs)
        return self
    async def __anext__(self):
        try:
            return dict(next(self._it))
        except StopIteration:
            raise StopAsyncIteration


class _Coll:
    def __init__(self, docs): self.docs = docs
    async def find_one(self, q, proj=None):
        return next((dict(d) for d in self.docs if _match(d, q)), None)
    def find(self, q=None, proj=None): return _Cursor([d for d in self.docs if _match(d, q or {})])
    async def count_documents(self, q): return 0
    async def update_one(self, q, u, upsert=False):
        for d in self.docs:
            if _match(d, q):
                d.update(u.get("$set") or {})
                return
        if upsert:
            self.docs.append({**{k: v for k, v in q.items() if not isinstance(v, dict)}, **(u.get("$setOnInsert") or {})})


class _DB:
    def __init__(self, **colls): self.__dict__.update({k: _Coll(v) for k, v in colls.items()})


def _db(**over):
    base = dict(
        users=[{"user_id": "u", "feature_flags": {"watch_with_coach": {"enabled": True}}}],
        games=[{"game_id": g, "user_id": "u", "user_color": "white", "result": res, "pgn": PGN,
                "opponent_name": "opp", "imported_at": f"2026-12-0{i}"}
               for i, (g, res) in enumerate([("new", "1-0"), ("ready", "0-1"), ("old", "1/2-1/2"),
                                            ("busy", "1-0")], start=1)],
        watch_sessions=[{"game_id": "ready", "schema_version": SCHEMA_VERSION, "counts": {"shown": 3}},
                        {"game_id": "old", "schema_version": SCHEMA_VERSION - 1, "counts": {"shown": 2}}],
        watch_queue=[{"game_id": "ready", "status": "done"}, {"game_id": "old", "status": "done"},
                     {"game_id": "busy", "status": "running", "source": "pressed", "stage": "reading",
                      "stage_at": datetime.now(timezone.utc).isoformat()}],
        watch_worker=[{"_id": "pc", "last_pass_at": datetime.now(timezone.utc).isoformat(), "every_s": 1}],
    )
    base.update(over)
    return _DB(**base)


class _User:
    user_id = "u"


def _view(doc):
    return {"stops": [{}] * int((doc.get("counts") or {}).get("shown") or 0)}


def test_the_list_gives_each_game_its_state_and_an_eta(monkeypatch):
    monkeypatch.setattr(r, "db", _db())
    monkeypatch.setattr(r, "user_scope_filter", lambda u: {"user_id": u.user_id})
    r._speed_cache.update(at=0.0, speed=None)
    games = {g["game_id"]: g for g in asyncio.run(r.watch_games(_User()))["games"]}
    assert games["ready"]["state"] == "ready" and games["ready"]["stops"] == 3
    assert games["ready"]["old_rules"] is False and "predicted" not in games["ready"]
    assert games["new"]["state"] == "not_started" and games["new"]["predicted"]["eta_seconds"] > 0
    assert games["old"]["old_rules"] is True and games["old"]["predicted"]["eta_seconds"] > 0
    assert games["busy"]["state"] == "preparing" and games["busy"]["progress"]["stage"] == "reading"
    assert [games[g]["result"] for g in ("new", "ready", "old")] == ["won", "lost", "draw"]


def test_a_press_on_an_old_session_remakes_it(monkeypatch):
    db = _db()
    monkeypatch.setattr(r, "db", db)
    monkeypatch.setattr(r, "user_scope_filter", lambda u: {"user_id": u.user_id})
    monkeypatch.setattr(r, "public_session", _view)
    r._speed_cache.update(at=0.0, speed=None)
    before = asyncio.run(r._state("old"))
    assert before["state"] == "ready" and before["old_rules"] is True     # still watchable meanwhile
    out = asyncio.run(r.request_watch("old", _User()))
    assert out["state"] == "preparing"
    row = next(d for d in db.watch_queue.docs if d["game_id"] == "old")
    assert row["status"] == "queued" and row["source"] == "pressed" and row["attempts"] == 0


# ---- the stops shown as they are written (20 Dec) ---------------------------------------------

SCRIPT = {"beats": [{"say": "What would you play here?", "board": "position", "upto": 0}], "remember": ""}


def _stop(ply, status="passed", **kw):
    return {"ply": ply, "move_number": ply // 2, "fen": "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1",
            "mover": "white", "is_user": False, "branches": [], "status": status, "script": SCRIPT, **kw}


def _writing(monkeypatch, stops, next_ply, status="running", version=SCHEMA_VERSION):
    db = _db(watch_queue=[{"game_id": "new", "status": status, "source": "pressed", "stage": "writing", "stops": 3,
                           "stage_at": datetime.now(timezone.utc).isoformat(),
                           "part": {"game_id": "new", "schema_version": version, "user_color": "white",
                                    "moves_uci": ["e2e4"], "stops": stops, "next_ply": next_ply}}])
    monkeypatch.setattr(r, "db", db)
    monkeypatch.setattr(r, "user_scope_filter", lambda u: {"user_id": u.user_id})
    r._speed_cache.update(at=0.0, speed=None)
    return db


def test_the_game_can_start_before_any_stop_is_written(monkeypatch):
    _writing(monkeypatch, [], 14)
    out = asyncio.run(r.request_watch("new", _User()))
    assert out["state"] == "preparing" and out["progress"]["stage"] == "writing"
    s = out["session"]
    assert s["partial"] is True and s["stops"] == [] and s["next_ply"] == 14 and s["moves"] == ["e2e4"]


def test_the_stops_written_so_far_are_sent_and_a_held_one_is_not(monkeypatch):
    _writing(monkeypatch, [_stop(14, packet={"secret": 1}), _stop(22, status="held")], 30)
    s = asyncio.run(r._state("new"))["session"]
    assert [x["ply"] for x in s["stops"]] == [14] and s["next_ply"] == 30
    assert "packet" not in s["stops"][0]


def test_stops_of_a_build_no_longer_running_or_of_older_rules_are_not_sent(monkeypatch):
    _writing(monkeypatch, [_stop(14)], 30, status="queued")
    assert "session" not in asyncio.run(r._state("new"))
    _writing(monkeypatch, [_stop(14)], 30, version=SCHEMA_VERSION - 1)
    assert "session" not in asyncio.run(r._state("new"))


def test_a_move_can_be_tried_at_a_stop_while_later_ones_are_being_written(monkeypatch):
    """2026-12-10: "I'll move a piece" answered "No stop at this move" until the whole lesson was written."""
    _writing(monkeypatch, [_stop(14), _stop(22, status="held")], 30)
    monkeypatch.setattr(r, "_judge_try_sync", lambda fen, san, mover, lines, best: {"san": san})

    def trying(ply):
        return asyncio.run(r.try_move("new", r.TryMove(ply=ply, san="e4"), user=_User()))
    assert trying(14) == {"san": "e4"}
    assert asyncio.run(r.line_shown("new", r.LineShown(ply=14), user=_User())) == {"kept": False}   # not his own stop
    for ply in (22, 30):      # held, and not written yet
        with pytest.raises(r.HTTPException) as e:
            trying(ply)
        assert e.value.status_code == 404
        with pytest.raises(r.HTTPException):
            asyncio.run(r.line_shown("new", r.LineShown(ply=ply), user=_User()))


def test_a_press_on_a_current_session_changes_nothing(monkeypatch):
    db = _db()
    monkeypatch.setattr(r, "db", db)
    monkeypatch.setattr(r, "user_scope_filter", lambda u: {"user_id": u.user_id})
    monkeypatch.setattr(r, "public_session", _view)
    out = asyncio.run(r.request_watch("ready", _User()))
    assert out["state"] == "ready" and out["old_rules"] is False
    assert next(d for d in db.watch_queue.docs if d["game_id"] == "ready")["status"] == "done"


def test_the_moves_are_counted_from_the_pgn():
    assert r._plies(PGN) == 16
    assert r._plies("") == 0


def test_a_longer_game_is_predicted_to_take_longer():
    worker = {"last_pass_at": NOW.isoformat(), "every_s": 1}
    short = p.predict(30, worker, SPEED, ahead=0, now=NOW)
    long_ = p.predict(120, worker, SPEED, ahead=0, now=NOW)
    assert 0 < short["eta_seconds"] < long_["eta_seconds"]
    assert abs(long_["eta_seconds"] - short["eta_seconds"] - 90 * SPEED["position"]) <= 1
    assert short["worker_online"] is True
    busy = p.predict(30, worker, SPEED, ahead=2, now=NOW)
    assert busy["eta_seconds"] > short["eta_seconds"]                  # games ahead of it add time
