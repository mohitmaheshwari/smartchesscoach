"""Watch open to every student (2026-12-09): the route gate, and the worker's prod snippets
(what the worker claims, the spend log) run against an in-memory Mongo.

Since 2026-12-14 (Mohit: "games should be moved in watch only when user asks for it") the
worker queues nothing by itself and builds only games a student pressed."""
import asyncio
import base64
import json
import sys
import types
from datetime import datetime, timedelta, timezone

import pytest

import scripts.watch_session_worker as w


# ---- a small in-memory stand-in for the pymongo calls these snippets make ----------------

def _cmp_ok(a, b):
    return type(a) is type(b) or (isinstance(a, (int, float)) and isinstance(b, (int, float)))


def _match(doc, q):
    for k, v in q.items():
        if k == "$or":
            if not any(_match(doc, s) for s in v):
                return False
            continue
        if k == "$and":
            if not all(_match(doc, s) for s in v):
                return False
            continue
        have = doc.get(k)
        if isinstance(v, dict) and any(op.startswith("$") for op in v):
            for op, arg in v.items():
                if op == "$ne" and have == arg:
                    return False
                if op == "$in" and have not in arg:
                    return False
                if op == "$nin" and have in arg:
                    return False
                if op == "$exists" and (k in doc) != arg:
                    return False
                if op in ("$lt", "$gt", "$gte"):
                    if have is None or not _cmp_ok(have, arg):
                        return False
                    if op == "$lt" and not have < arg:
                        return False
                    if op == "$gt" and not have > arg:
                        return False
                    if op == "$gte" and not have >= arg:
                        return False
        elif have != v:
            return False
    return True


def _project(doc, proj):
    if not proj:
        return dict(doc)
    keep = [k for k, v in proj.items() if v and k != "_id"]
    out = {k: doc[k] for k in keep if k in doc} if keep else dict(doc)
    if not keep:
        for k in proj:
            out.pop(k, None)
    return out


class _Cursor:
    """Sorts and limits on whole documents, projects last (as Mongo does)."""
    def __init__(self, docs, proj):
        self.docs, self.proj = list(docs), proj

    def sort(self, key, direction=1):
        return _Cursor(sorted(self.docs, key=lambda d: d.get(key) or "", reverse=direction == -1), self.proj)

    def limit(self, n):
        return _Cursor(self.docs[:n], self.proj)

    def __iter__(self):
        return iter([_project(d, self.proj) for d in self.docs])


class _Coll:
    def __init__(self, docs=None):
        self.docs = [dict(d) for d in (docs or [])]

    def create_index(self, *a, **k):
        return None

    def find(self, q=None, proj=None):
        return _Cursor([d for d in self.docs if _match(d, q or {})], proj)

    def find_one(self, q=None, proj=None):
        found = list(self.find(q, proj))
        return found[0] if found else None

    def distinct(self, key, q=None):
        return sorted({d.get(key) for d in self.docs if _match(d, q or {}) and d.get(key) is not None})

    def _apply(self, d, u):
        d.update(u.get("$set") or {})
        for k in u.get("$unset") or {}:
            d.pop(k, None)
        for k, v in (u.get("$inc") or {}).items():
            d[k] = d.get(k, 0) + v

    def update_one(self, q, u, upsert=False):
        for d in self.docs:
            if _match(d, q):
                self._apply(d, u)
                return types.SimpleNamespace(upserted_id=None, modified_count=1)
        if not upsert:
            return types.SimpleNamespace(upserted_id=None, modified_count=0)
        d = {k: v for k, v in q.items() if not k.startswith("$") and not isinstance(v, dict)}
        d.update(u.get("$setOnInsert") or {})
        self._apply(d, u)
        self.docs.append(d)
        return types.SimpleNamespace(upserted_id=d.get("_id", d.get("game_id")), modified_count=0)

    def replace_one(self, q, doc, upsert=False):
        self.docs = [d for d in self.docs if not _match(d, q)] + [dict(doc)]

    def find_one_and_update(self, q, u, projection=None):
        for d in self.docs:
            if _match(d, q):
                before = _project(d, projection)
                self._apply(d, u)
                return before
        return None


class _DB(dict):
    def __getattr__(self, name):
        return self.setdefault(name, _Coll())

    def __getitem__(self, name):
        return self.setdefault(name, _Coll())


def run(script, payload, db, monkeypatch, capsys):
    """Run a prod snippet exactly as remote() sends it, against db; return its RESULT_JSON."""
    fake = types.ModuleType("pymongo")
    fake.MongoClient = lambda url: {"chess_coach": db}
    monkeypatch.setitem(sys.modules, "pymongo", fake)
    monkeypatch.setenv("MONGO_URL", "mongodb://fake")
    monkeypatch.delenv("DB_NAME", raising=False)
    encoded = base64.b64encode(json.dumps(payload, default=str).encode()).decode()
    capsys.readouterr()
    exec(script % {"payload": encoded}, {"__name__": "__remote__"})
    out = [line for line in capsys.readouterr().out.splitlines() if line.startswith("RESULT_JSON:")]
    return json.loads(out[-1][len("RESULT_JSON:"):])


NOW = datetime.now(timezone.utc)
TODAY = NOW.date().isoformat()


def _claim(db, mp, limit=2, **kw):
    payload = {"limit": limit, "game_id": None, "lease_minutes": 60, "every_s": 1, **kw}
    return run(w._REMOTE_CLAIM, payload, db, *mp)


@pytest.fixture
def mp(monkeypatch, capsys):
    return monkeypatch, capsys


# ---- only what a student asked for --------------------------------------------------------

def _games(uid, n):
    return [{"game_id": f"{uid}{i}", "user_id": uid, "is_analyzed": True, "imported_at": f"2026-12-0{i}",
             "pgn": "1. e4 e5", "user_color": "white"} for i in range(1, n + 1)]


def test_the_worker_queues_nothing_by_itself():
    assert not hasattr(w, "_REMOTE_ACTIVE") and not hasattr(w, "active_students")


def test_a_pass_with_no_press_builds_nothing(mp):
    db = _DB(games=_Coll(_games("a", 7)))
    res = _claim(db, mp)
    assert res["rows"] == [] and db.watch_queue.docs == []


def test_a_row_queued_automatically_before_is_left_alone(mp):
    db = _DB(games=_Coll(_games("a", 3)),
             watch_queue=_Coll([{"game_id": "auto", "status": "queued", "source": "latest", "created_at": "1"},
                                {"game_id": "mine", "status": "queued", "source": "pressed", "created_at": "2",
                                 "pressed_at": "2"}]))
    res = _claim(db, mp)
    assert [r["queue"]["game_id"] for r in res["rows"]] == ["mine"]
    assert next(r for r in db.watch_queue.docs if r["game_id"] == "auto")["status"] == "queued"


def test_a_pressed_game_is_claimed_first_behind_any_backlog(mp):
    backlog = [{"game_id": f"auto{i:03d}", "status": "queued", "source": "latest", "created_at": f"{i:03d}"}
               for i in range(300)]
    db = _DB(watch_queue=_Coll(backlog + [{"game_id": "mine", "status": "queued", "source": "pressed",
                                           "created_at": "999", "pressed_at": "999"}]))
    res = _claim(db, mp, limit=1)
    assert [r["queue"]["game_id"] for r in res["rows"]] == ["mine"]


def test_presses_are_built_in_the_order_they_were_pressed(mp):
    # "late" was queued long ago by the old automatic queue, then pressed last.
    db = _DB(watch_queue=_Coll([
        {"game_id": "late", "status": "queued", "source": "pressed", "created_at": "01", "pressed_at": "30"},
        {"game_id": "early", "status": "queued", "source": "pressed", "created_at": "20", "pressed_at": "20"}]))
    res = _claim(db, mp, limit=2)
    assert [r["queue"]["game_id"] for r in res["rows"]] == ["early", "late"]


def test_a_pressed_build_that_died_is_taken_back_an_automatic_one_is_not(mp):
    past = (NOW - timedelta(minutes=5)).isoformat()
    db = _DB(watch_queue=_Coll([
        {"game_id": "auto", "status": "running", "source": "latest", "lease_until": past},
        {"game_id": "mine", "status": "running", "source": "pressed", "lease_until": past, "pressed_at": "5"}]))
    res = _claim(db, mp)
    assert [r["queue"]["game_id"] for r in res["rows"]] == ["mine"]


def test_only_a_pressed_row_wakes_the_worker():
    assert '"source": "pressed"' in w._REMOTE_WATCH


# ---- the spend log --------------------------------------------------------------------------

def test_each_finished_game_adds_its_cost_once_automatic_and_pressed_apart(mp):
    db = _DB(watch_queue=_Coll([{"game_id": "g1", "status": "running", "source": "latest"},
                                {"game_id": "g2", "status": "running", "source": "pressed"}]))
    for gid, cost in (("g1", 0.4), ("g2", 0.3), ("g1", 0.4)):   # g1 sent twice after a lost reply
        run(w._REMOTE_WRITE, {"session": {"game_id": gid, "cost_usd": cost}}, db, *mp)
    day = db.watch_spend.find_one({"_id": TODAY})
    assert day["latest_usd"] == pytest.approx(0.4) and day["latest_games"] == 1
    assert day["pressed_usd"] == pytest.approx(0.3) and day["pressed_games"] == 1
    assert len(db.watch_sessions.docs) == 2


# ---- the stops written so far (20 Dec) -------------------------------------------------------

PART = {"game_id": "g", "schema_version": 7, "stops": [{"ply": 14}], "next_ply": 30}


def test_the_stops_so_far_sit_on_the_queue_row_until_the_lesson_is_saved(mp):
    db = _DB(watch_queue=_Coll([{"game_id": "g", "status": "running", "source": "pressed"}]))
    run(w._REMOTE_STOPS, {"game_id": "g", "part": PART}, db, *mp)
    assert db.watch_queue.docs[0]["part"] == PART
    run(w._REMOTE_WRITE, {"session": {"game_id": "g", "cost_usd": 0.1}}, db, *mp)
    assert "part" not in db.watch_queue.docs[0] and len(db.watch_sessions.docs) == 1
    run(w._REMOTE_STOPS, {"game_id": "g", "part": PART}, db, *mp)      # a late report
    assert "part" not in db.watch_queue.docs[0]


@pytest.mark.parametrize("status", ["queued", "failed"])
def test_a_build_given_back_takes_its_stops_with_it(mp, status):
    db = _DB(watch_queue=_Coll([{"game_id": "g", "status": "running", "source": "pressed", "part": PART}]))
    run(w._REMOTE_RELEASE, {"game_id": "g", "status": status, "error": "x", "free": True, "max_requeues": 2}, db, *mp)
    assert db.watch_queue.docs[0]["status"] == status and "part" not in db.watch_queue.docs[0]


def test_a_build_that_died_is_taken_up_again_without_its_old_stops(mp):
    past = (NOW - timedelta(minutes=5)).isoformat()
    db = _DB(watch_queue=_Coll([{"game_id": "g", "status": "running", "source": "pressed", "lease_until": past,
                                 "pressed_at": "5", "part": PART}]))
    assert "part" not in _claim(db, mp)["rows"][0]["queue"]
    assert "part" not in db.watch_queue.docs[0]


def test_the_worker_reports_each_stop_and_a_failed_report_stops_nothing(monkeypatch, tmp_path):
    sent, saved = [], []

    def remote(script, payload):
        sent.append(payload.get("part") or payload.get("stage"))
        raise RuntimeError("ssh down")

    def build(game, tools, on_stage=None, fallback_elo=None, on_stops=None):
        on_stops(PART)
        return {"game_id": "g", "counts": {"stops": 2, "shown": 2}, "cost_usd": 0.1,
                "seconds": {"engine": 1.0, "writer": 2.0}}

    monkeypatch.setattr(w, "PENDING_DIR", tmp_path)
    monkeypatch.setattr(w, "remote", remote)
    monkeypatch.setattr(w, "build", build)
    monkeypatch.setattr(w, "send_one", saved.append)
    game = {"game_id": "g", "user_id": "a", "pgn": "1. e4 e5", "user_color": "white"}
    w.process([{"queue": {"game_id": "g"}, "game": game}], None)
    w._stage_lane.submit(lambda: None).result(timeout=5)
    assert sent == ["reading", PART, "saving"] and len(saved) == 1


# ---- the routes ----------------------------------------------------------------------------

def test_every_signed_in_student_has_watch():
    from routes import coach_watch
    user = types.SimpleNamespace(user_id="no_flag_user")
    assert asyncio.run(coach_watch._enabled(user)) is True
