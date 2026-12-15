"""A built Watch session survives a failed write to prod and is sent by the next pass.

2026-12-07: a pressed game built in 8 minutes, then the ssh write timed out on the
overloaded shared box. The exception escaped main(), Task Scheduler dropped the
traceback, and the queue row sat at "running" with nothing in the log.
"""
import json
import logging
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import watch_session_worker as w  # noqa: E402


@pytest.fixture
def pending_dir(tmp_path, monkeypatch):
    d = tmp_path / "pending"
    monkeypatch.setattr(w, "PENDING_DIR", d)
    return d


def _write_session(d: Path, gid: str) -> Path:
    d.mkdir(parents=True, exist_ok=True)
    p = d / f"{gid}.json"
    p.write_text(json.dumps({"game_id": gid, "stops": []}), encoding="utf-8")
    return p


def test_failed_write_keeps_the_session_and_logs(pending_dir, monkeypatch, caplog):
    p = _write_session(pending_dir, "g1")

    def boom(script, payload):
        raise RuntimeError("remote failed (255): timed out")

    monkeypatch.setattr(w, "remote", boom)
    with caplog.at_level(logging.ERROR, logger="watch_session_worker"):
        assert w.send_one(p) is False
    assert p.exists()
    assert "write to prod failed for g1" in caplog.text


def test_next_pass_sends_pending_and_removes_it(pending_dir, monkeypatch):
    p = _write_session(pending_dir, "g2")
    sent = []
    monkeypatch.setattr(w, "remote", lambda script, payload: sent.append(payload["session"]["game_id"]) or {"ok": True})
    w.send_pending()
    assert sent == ["g2"]
    assert not p.exists()


def test_send_pending_with_no_dir_is_a_no_op(pending_dir, monkeypatch):
    monkeypatch.setattr(w, "remote", lambda *a: pytest.fail("nothing to send"))
    w.send_pending()


def test_a_file_that_is_not_a_session_is_logged_once_and_never_sent(pending_dir, monkeypatch, caplog):
    """2026-12-14: pending/done.json held only counts/cost/seconds and failed with
    KeyError 'game_id' on every pass, 10,942 times. It is kept, not deleted."""
    pending_dir.mkdir(parents=True)
    bad = pending_dir / "done.json"
    bad.write_text(json.dumps({"counts": {}, "cost_usd": 0.1, "seconds": {}}), encoding="utf-8")
    good = _write_session(pending_dir, "g3")
    sent = []
    monkeypatch.setattr(w, "remote", lambda script, payload: sent.append(payload["session"]["game_id"]) or {"ok": True})
    monkeypatch.setattr(w, "_not_a_session", set())
    with caplog.at_level(logging.WARNING, logger="watch_session_worker"):
        w.send_pending()
        w.send_pending()
    assert sent == ["g3"] and not good.exists()
    assert bad.exists()
    assert caplog.text.count("is not a Watch session") == 1
