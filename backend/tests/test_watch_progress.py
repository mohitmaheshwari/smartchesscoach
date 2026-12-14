"""The Watch waiting card's step, time left and "is anyone building" (services/watch_session/progress.py)."""
from datetime import datetime, timedelta, timezone

from services.watch_session import progress as p

NOW = datetime(2026, 12, 8, 3, 0, tzinfo=timezone.utc)
SPEED = {"position": 4.0, "stop": 60.0}


def iso(seconds_ago):
    return (NOW - timedelta(seconds=seconds_ago)).isoformat()


def test_rates_are_medians_of_past_builds():
    hist = [{"counts": {"positions": 61, "stops": 2}, "seconds": {"engine": 244.0, "writer": 120.0}},
            {"counts": {"positions": 50, "stops": 1}, "seconds": {"engine": 150.0, "writer": 47.0}},
            {"counts": {"positions": 40, "stops": 0}, "seconds": {"engine": 200.0, "writer": 0}}]
    r = p.rates(hist)
    assert r["position"] == 4.0          # median of 4.0, 3.0, 5.0
    assert r["stop"] == (60.0 + 47.0) / 2


def test_rates_fall_back_with_no_history():
    assert p.rates([]) == {"position": p.DEFAULT_SECONDS_PER_POSITION, "stop": p.DEFAULT_SECONDS_PER_STOP}


def test_waiting_counts_the_next_pass_and_the_build():
    worker = {"last_pass_at": iso(120), "every_s": 300}
    out = p.estimate({"status": "queued"}, worker, SPEED, ahead=0, now=NOW)
    one_build = 4.0 * p.DEFAULT_PLIES + 60.0 * p.DEFAULT_STOPS + p.SAVE_SECONDS
    assert out["stage"] == "waiting" and out["worker_online"] is True
    assert out["eta_seconds"] == int(180 + one_build)


def test_games_ahead_add_a_build_each():
    worker = {"last_pass_at": iso(0), "every_s": 300}
    alone = p.estimate({"status": "queued"}, worker, SPEED, ahead=0, now=NOW)["eta_seconds"]
    behind_two = p.estimate({"status": "queued"}, worker, SPEED, ahead=2, now=NOW)["eta_seconds"]
    assert behind_two > alone


def test_worker_not_seen_for_twenty_minutes_is_offline():
    out = p.estimate({"status": "queued"}, {"last_pass_at": iso(21 * 60)}, SPEED, ahead=0, now=NOW)
    assert out["worker_online"] is False
    assert p.estimate({"status": "queued"}, None, SPEED, ahead=0, now=NOW)["worker_online"] is False


def test_a_long_read_is_not_offline_because_the_step_was_stamped():
    row = {"status": "running", "stage": "reading", "stage_at": iso(5 * 60), "plies": 120}
    out = p.estimate(row, {"last_pass_at": iso(30 * 60)}, SPEED, ahead=0, now=NOW)
    assert out["worker_online"] is True


def test_reading_moves_the_bar_and_counts_down():
    row = {"status": "running", "stage": "reading", "stage_at": iso(100), "plies": 60}
    out = p.estimate(row, {"last_pass_at": iso(100)}, SPEED, ahead=0, now=NOW)
    assert out["stage"] == "reading"
    assert out["eta_seconds"] == int(240 - 100 + 120 + p.SAVE_SECONDS)
    lo, hi = p.BAR["reading"]
    assert lo < out["fraction"] < hi


def test_writing_uses_the_real_stop_count():
    row = {"status": "running", "stage": "writing", "stage_at": iso(30), "stops": 3}
    out = p.estimate(row, {"last_pass_at": iso(30)}, SPEED, ahead=0, now=NOW)
    assert out["stage"] == "writing"
    assert out["eta_seconds"] == int(180 - 30 + p.SAVE_SECONDS)


def test_past_the_estimate_says_no_number_rather_than_a_negative_one():
    row = {"status": "running", "stage": "writing", "stage_at": iso(900), "stops": 1}
    out = p.estimate(row, {"last_pass_at": iso(900)}, SPEED, ahead=0, now=NOW)
    assert out["eta_seconds"] is None
    assert out["fraction"] <= p.BAR["writing"][1]


def test_a_row_from_the_old_worker_with_no_stage_reads_as_reading():
    row = {"status": "running", "started_at": iso(60)}
    out = p.estimate(row, {"last_pass_at": iso(60)}, SPEED, ahead=0, now=NOW)
    assert out["stage"] == "reading" and out["eta_seconds"] > 0


# --- the route returns the progress with a waiting game ------------------------
import asyncio  # noqa: E402


class _Cursor:
    def __init__(self, docs): self.docs = docs
    def sort(self, *a, **k): return self
    def limit(self, n): self.docs = self.docs[:n]; return self
    async def to_list(self, n): return list(self.docs[:n])


class _Coll:
    def __init__(self, docs): self.docs = docs
    async def find_one(self, q, proj=None):
        for d in self.docs:
            if all(d.get(k) == v for k, v in q.items() if not isinstance(v, dict)):
                return dict(d)
        return None
    def find(self, q=None, proj=None): return _Cursor(list(self.docs))
    async def count_documents(self, q): return 0


class _DB:
    def __init__(self, **colls): self.__dict__.update({k: _Coll(v) for k, v in colls.items()})


def test_route_returns_progress_for_a_waiting_game(monkeypatch):
    from routes import coach_watch as r
    now = datetime.now(timezone.utc)
    db = _DB(watch_sessions=[], watch_worker=[{"_id": "pc", "last_pass_at": now.isoformat(), "every_s": 300}],
             watch_queue=[{"game_id": "g", "status": "running", "source": "pressed", "stage": "writing",
                           "stage_at": now.isoformat(), "stops": 2}])
    monkeypatch.setattr(r, "db", db)
    r._speed_cache.update(at=0.0, speed=None)
    out = asyncio.run(r._state("g"))
    assert out["state"] == "preparing"
    assert out["progress"]["stage"] == "writing"
    assert out["progress"]["worker_online"] is True
    assert out["progress"]["eta_seconds"] > 0
