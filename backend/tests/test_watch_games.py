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
        elif isinstance(v, dict) and "$ne" in v:
            if doc.get(k) == v["$ne"]:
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
        watch_prepared=[],
        watch_sessions=[{"game_id": "ready", "schema_version": SCHEMA_VERSION, "counts": {"shown": 3}},
                        {"game_id": "old", "schema_version": SCHEMA_VERSION - 1, "counts": {"shown": 2}}],
        watch_queue=[{"game_id": "ready", "status": "done"}, {"game_id": "old", "status": "done"},
                     {"game_id": "busy", "status": "running", "stage": "reading",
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


# ---- the engine half done in the background, the words when it is opened (2026-12-10) -------

def _stop(ply, **kw):
    return {"ply": ply, "move_number": ply // 2, "fen": "x", "mover": "white", "is_user": True, "branches": [], **kw}


def _ready(db, monkeypatch):
    monkeypatch.setattr(r, "db", db)
    monkeypatch.setattr(r, "user_scope_filter", lambda u: {"user_id": u.user_id})
    r._speed_cache.update(at=0.0, speed=None)


def _prepared(status, source="latest", **over):
    return _db(
        watch_queue=[{"game_id": "new", "status": status, "source": source, "attempts": 0, "ready_stops": 2}],
        watch_prepared=[{"game_id": "new", "schema_version": SCHEMA_VERSION, "user_color": "white",
                         "moves_uci": ["e2e4"], "stops": [_stop(14), _stop(30)]}], **over)


def test_a_game_read_in_the_background_is_quick_to_open(monkeypatch):
    db = _prepared("prepared")
    _ready(db, monkeypatch)
    row = {g["game_id"]: g for g in asyncio.run(r.watch_games(_User()))["games"]}["new"]
    assert row["state"] == "not_started" and row["prepared"] is True
    plain = p.predict(16, {"last_pass_at": NOW.isoformat(), "every_s": 1}, SPEED, 0, now=NOW)
    ready = p.predict(16, {"last_pass_at": NOW.isoformat(), "every_s": 1}, SPEED, 0, now=NOW, ready_stops=1)
    assert ready["eta_seconds"] < plain["eta_seconds"]


def test_opening_it_asks_for_the_words_and_starts_the_game_at_once(monkeypatch):
    db = _prepared("prepared")
    _ready(db, monkeypatch)
    out = asyncio.run(r.request_watch("new", _User()))
    row = db.watch_queue.docs[0]
    assert row["status"] == "queued" and row["source"] == "pressed"
    assert out["state"] == "preparing"
    s = out["session"]
    assert s["partial"] is True and s["stops"] == [] and s["next_ply"] == 14 and s["moves"] == ["e2e4"]


def test_the_stops_written_so_far_are_shown_and_a_held_one_is_not(monkeypatch):
    db = _prepared("running", source="pressed")
    script = {"beats": [{"say": "What would you play here?", "board": "position", "upto": 0}], "remember": "r"}
    db.watch_prepared.docs[0]["written"] = [_stop(14, status="passed", script=script, packet={"secret": 1})]
    _ready(db, monkeypatch)
    s = asyncio.run(r._state("new"))["session"]
    assert [x["ply"] for x in s["stops"]] == [14] and s["next_ply"] == 30
    assert "packet" not in s["stops"][0]
    db.watch_prepared.docs[0]["written"].append(_stop(30, status="held", script=script))
    s = asyncio.run(r._state("new"))["session"]
    assert [x["ply"] for x in s["stops"]] == [14] and s["next_ply"] is None


def test_a_move_can_be_tried_at_a_stop_while_later_ones_are_being_written(monkeypatch):
    """2026-12-10, on the test copy: "I'll move a piece" answered "No stop at this move" until
    the whole lesson was written."""
    db = _prepared("running", source="pressed")
    db.watch_prepared.docs[0]["written"] = [_stop(14, status="passed", script={"beats": []}),
                                            _stop(22, status="held", script={"beats": []})]
    _ready(db, monkeypatch)
    monkeypatch.setattr(r, "_judge_try_sync", lambda fen, san, mover, lines: {"san": san})
    user = type("U", (), {"user_id": "u", "role": "user", "is_reviewer": False})()

    def trying(ply):
        return asyncio.run(r.try_move("new", r.TryMove(ply=ply, san="e4"), user=user))
    assert trying(14) == {"san": "e4"}
    for ply in (22, 30):      # held, and not written yet
        with pytest.raises(r.HTTPException) as e:
            trying(ply)
        assert e.value.status_code == 404


def test_lines_prepared_under_older_rules_are_not_shown(monkeypatch):
    db = _prepared("queued", source="pressed")
    db.watch_prepared.docs[0]["schema_version"] = SCHEMA_VERSION - 1
    _ready(db, monkeypatch)
    assert "session" not in asyncio.run(r._state("new"))


def test_opening_a_game_while_it_is_being_read_makes_it_the_students(monkeypatch):
    for status in ("queued", "running"):
        db = _db(watch_queue=[{"game_id": "new", "status": status, "source": "latest", "attempts": 1}])
        _ready(db, monkeypatch)
        assert asyncio.run(r.request_watch("new", _User()))["state"] == "preparing"
        row = db.watch_queue.docs[0]
        assert row["status"] == status and row["source"] == "pressed"


def test_opening_it_just_as_the_worker_puts_it_down_still_gets_the_words(monkeypatch):
    db = _db(watch_queue=[{"game_id": "new", "status": "running", "source": "latest", "attempts": 1}])
    _ready(db, monkeypatch)
    seen = r._state

    async def put_down_meanwhile(game_id):
        out = await seen(game_id)
        db.watch_queue.docs[0]["status"] = "prepared"
        return out
    monkeypatch.setattr(r, "_state", put_down_meanwhile)
    asyncio.run(r.request_watch("new", _User()))
    row = db.watch_queue.docs[0]
    assert row["status"] == "queued" and row["source"] == "pressed"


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
