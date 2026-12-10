"""Watch open to every student (2026-12-09): the route gate, and the worker's prod snippets
(who is queued automatically, the daily cap, the spend log) run against an in-memory Mongo."""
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
                if op in ("$lt", "$gte"):
                    if have is None or not _cmp_ok(have, arg):
                        return False
                    if op == "$lt" and not have < arg:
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
    if not keep and proj.get("_id") == 0:
        out.pop("_id", None)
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

    def delete_one(self, q):
        hit = next((d for d in self.docs if _match(d, q)), None)
        if hit is not None:
            self.docs.remove(hit)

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


def _claim(db, mp, cap, active, limit=2, **kw):
    payload = {"limit": limit, "game_id": None, "daily_cap_usd": cap, "active_ids": active, "latest_n": 5,
               "lease_minutes": 60, "every_s": 1, "schema_version": 7, **kw}
    return run(w._REMOTE_CLAIM, payload, db, *mp)


@pytest.fixture
def mp(monkeypatch, capsys):
    return monkeypatch, capsys


# ---- who is active --------------------------------------------------------------------------

def test_active_is_a_recent_import_or_login_in_either_date_type(mp):
    recent, old = NOW - timedelta(days=2), NOW - timedelta(days=30)
    db = _DB(games=_Coll([{"user_id": "a", "imported_at": recent.isoformat()},
                          {"user_id": "b", "imported_at": recent},
                          {"user_id": "c", "imported_at": old.isoformat()}]),
             users=_Coll([{"user_id": "d", "last_login": recent.isoformat()},
                          {"user_id": "e", "last_login": old},
                          {"user_id": "c"}]))
    assert run(w._REMOTE_ACTIVE, {"active_days": 7}, db, *mp)["ids"] == ["a", "b", "d"]


# ---- the automatic queue and the cap --------------------------------------------------------

def _games(uid, n):
    return [{"game_id": f"{uid}{i}", "user_id": uid, "is_analyzed": True, "imported_at": f"2026-12-0{i}",
             "pgn": "1. e4 e5", "user_color": "white"} for i in range(1, n + 1)]


def test_only_active_students_are_queued_and_only_their_latest_five(mp):
    db = _DB(games=_Coll(_games("a", 7) + _games("z", 3)))
    res = _claim(db, mp, cap=40, active=["a"], limit=0)
    assert res["queued_latest"] == 5 and res["auto_open"] is True
    queued = {r["game_id"] for r in db.watch_queue.docs}
    assert queued == {"a7", "a6", "a5", "a4", "a3"}
    assert all(r["source"] == "latest" for r in db.watch_queue.docs)


def test_past_the_cap_nothing_new_is_queued_and_only_pressed_games_are_built(mp):
    db = _DB(games=_Coll(_games("a", 3)),
             watch_spend=_Coll([{"_id": TODAY, "latest_usd": 40.2}]),
             watch_queue=_Coll([{"game_id": "auto", "status": "queued", "source": "latest", "created_at": "1"},
                                {"game_id": "mine", "status": "queued", "source": "pressed", "created_at": "2"}]))
    res = _claim(db, mp, cap=40, active=["a"])
    assert res["auto_open"] is False and res["queued_latest"] == 0
    assert [r["queue"]["game_id"] for r in res["rows"]] == ["mine"]
    assert next(r for r in db.watch_queue.docs if r["game_id"] == "auto")["status"] == "queued"


def test_a_pressed_game_is_claimed_first_behind_any_backlog(mp):
    backlog = [{"game_id": f"auto{i:03d}", "status": "queued", "source": "latest", "created_at": f"{i:03d}"}
               for i in range(300)]
    db = _DB(watch_queue=_Coll(backlog + [{"game_id": "mine", "status": "queued", "source": "pressed",
                                           "created_at": "999"}]))
    res = _claim(db, mp, cap=40, active=[], limit=1)
    assert [r["queue"]["game_id"] for r in res["rows"]] == ["mine"]


def test_no_cap_when_set_to_zero(mp):
    db = _DB(watch_spend=_Coll([{"_id": TODAY, "latest_usd": 999.0}]))
    assert _claim(db, mp, cap=0, active=[])["auto_open"] is True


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


# ---- the engine half in the background, the words when it is opened (2026-12-10) ------------

PREP = {"game_id": "g", "user_id": "a", "schema_version": 7, "stops": [{"ply": 14}, {"ply": 30}]}


def _put_down(db, mp, may_wait=True):
    return run(w._REMOTE_PREPARED, {"prepared": PREP, "may_wait": may_wait}, db, *mp)["waits"]


def test_a_game_nobody_opened_stops_at_prepared(mp):
    db = _DB(watch_queue=_Coll([{"game_id": "g", "status": "running", "source": "latest", "attempts": 2}]))
    assert _put_down(db, mp) is True
    row = db.watch_queue.docs[0]
    assert (row["status"], row["ready_stops"], row["attempts"]) == ("prepared", 2, 0)
    assert _claim(db, mp, cap=40, active=[])["rows"] == []      # and no pass picks it up again


def test_a_game_the_student_opened_meanwhile_goes_on_to_the_words(mp):
    db = _DB(watch_queue=_Coll([{"game_id": "g", "status": "running", "source": "pressed"}]))
    assert _put_down(db, mp) is False
    assert db.watch_queue.docs[0]["status"] == "running" and len(db.watch_prepared.docs) == 1


def test_a_game_with_nothing_to_stop_for_does_not_wait(mp):
    db = _DB(watch_queue=_Coll([{"game_id": "g", "status": "running", "source": "latest"}]))
    assert _put_down(db, mp, may_wait=False) is False
    assert db.watch_queue.docs[0]["status"] == "running"


def test_the_claim_hands_over_the_engine_half_only_under_the_current_rules(mp):
    for version, expected in ((7, 2), (6, None)):
        db = _DB(watch_queue=_Coll([{"game_id": "g", "status": "queued", "source": "pressed"}]),
                 watch_prepared=_Coll([{**PREP, "schema_version": version}]))
        got = _claim(db, mp, cap=40, active=[])["rows"][0]["prepared"]
        assert (len(got["stops"]) if got else None) == expected


def test_a_finished_game_clears_its_engine_half_and_a_late_report_does_not_bring_it_back(mp):
    db = _DB(watch_queue=_Coll([{"game_id": "g", "status": "running", "source": "pressed"}]),
             watch_prepared=_Coll([dict(PREP)]))
    run(w._REMOTE_STOPS, {"game_id": "g", "written": [{"ply": 14}]}, db, *mp)
    assert db.watch_prepared.docs[0]["written"] == [{"ply": 14}]
    run(w._REMOTE_WRITE, {"session": {"game_id": "g", "cost_usd": 0.1}}, db, *mp)
    run(w._REMOTE_STOPS, {"game_id": "g", "written": [{"ply": 14}]}, db, *mp)
    assert db.watch_prepared.docs == [] and len(db.watch_sessions.docs) == 1


class _Worker:
    """process() with the engine, the model and prod replaced: what was called, in order."""
    def __init__(self, monkeypatch, tmp_path, waits):
        self.calls = []
        monkeypatch.setattr(w, "PENDING_DIR", tmp_path)
        monkeypatch.setattr(w, "prepare", lambda game, tools: self.calls.append("engine") or {
            **PREP, "seconds": {"engine": 1.0}})
        monkeypatch.setattr(w, "write", lambda prep, on_stops=None: self.calls.append("words") or {
            **prep, "counts": {"stops": 2, "shown": 2}, "cost_usd": 0.1, "seconds": {"engine": 1.0, "writer": 2.0}})
        monkeypatch.setattr(w, "report_stage", lambda *a, **k: None)
        monkeypatch.setattr(w, "send_one", lambda path: self.calls.append("saved"))

        def remote(script, payload):
            assert script is w._REMOTE_PREPARED
            self.calls.append("prepared")
            return {"waits": waits and payload["may_wait"]}
        monkeypatch.setattr(w, "remote", remote)


GAME = {"game_id": "g", "user_id": "a", "pgn": "1. e4 e5", "user_color": "white"}


def test_the_background_pass_runs_the_engine_and_no_words(monkeypatch, tmp_path):
    k = _Worker(monkeypatch, tmp_path, waits=True)
    w.process([{"queue": {"game_id": "g"}, "game": GAME}], None)
    assert k.calls == ["engine", "prepared"]


def test_opening_a_prepared_game_runs_the_words_and_no_engine(monkeypatch, tmp_path):
    k = _Worker(monkeypatch, tmp_path, waits=True)
    w.process([{"queue": {"game_id": "g"}, "game": GAME, "prepared": dict(PREP)}], None)
    assert k.calls == ["words", "saved"]


def test_opening_an_unread_game_runs_both(monkeypatch, tmp_path):
    k = _Worker(monkeypatch, tmp_path, waits=False)
    w.process([{"queue": {"game_id": "g"}, "game": GAME}], None)
    assert k.calls == ["engine", "prepared", "words", "saved"]


def test_the_switch_back_to_words_ahead(monkeypatch, tmp_path):
    k = _Worker(monkeypatch, tmp_path, waits=True)
    monkeypatch.setattr(w, "WORDS_AHEAD", True)
    w.process([{"queue": {"game_id": "g"}, "game": GAME}], None)
    assert k.calls == ["engine", "prepared", "words", "saved"]


# ---- the routes ----------------------------------------------------------------------------

def test_every_signed_in_student_has_watch():
    from routes import coach_watch
    user = types.SimpleNamespace(user_id="no_flag_user")
    assert asyncio.run(coach_watch._enabled(user)) is True
