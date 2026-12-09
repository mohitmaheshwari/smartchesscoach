"""The Watch writer runs on gpt-6-luna (Mohit, 2026-12-09), relayed through the prod container's key.

What these pin:
- a non-Claude writer gets the STYLE rules on top of SYSTEM; a Claude writer keeps SYSTEM alone;
- the schema sent to OpenAI is strict (without it Luna sometimes sent back the schema itself);
- an OpenAI answer is parsed and priced from its usage; a relay error is retried, then raised.
"""
import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import watch_session_worker as w  # noqa: E402
from services.watch_session import writer  # noqa: E402


def test_default_writer_is_luna_and_checker_is_claude():
    assert writer.WRITER_MODEL == "gpt-6-luna"
    assert writer.CHECKER_MODEL.startswith("claude")


def test_style_only_for_non_claude_writers():
    assert writer.writer_system("gpt-6-luna") == writer.SYSTEM + writer.STYLE
    assert writer.writer_system("claude-opus-5-5") == writer.SYSTEM
    assert "STYLE RULES" in writer.STYLE and "allows mate" in writer.STYLE


def test_strict_schema_closes_every_object():
    s = w.strict_schema(writer.SCHEMA)
    assert s["additionalProperties"] is False and set(s["required"]) == {"beats", "remember"}
    item = s["properties"]["beats"]["items"]
    assert item["additionalProperties"] is False and set(item["required"]) == {"say", "board", "upto"}
    assert "additionalProperties" not in writer.SCHEMA      # the shared schema is not changed in place


def _proc(obj, code=0):
    return SimpleNamespace(stdout="noise\nRESULT_JSON:" + json.dumps(obj) + "\n", stderr="", returncode=code)


def _answer(content, prompt=1000, completion=2000, cached=0):
    return {"choices": [{"message": {"content": json.dumps(content)}}],
            "usage": {"prompt_tokens": prompt, "completion_tokens": completion,
                      "prompt_tokens_details": {"cached_tokens": cached}}}


def test_openai_ask_parses_and_prices(monkeypatch):
    sent = {}

    def fake_run(cmd, input, **kw):
        sent["cmd"], sent["input"], sent["timeout"] = cmd, input, kw["timeout"]
        return _proc(_answer({"beats": [], "remember": "x"}))

    monkeypatch.setattr(w.subprocess, "run", fake_run)
    ans, cost = w.openai_ask("SYS", "FACTS", writer.SCHEMA, "gpt-6-luna")
    assert ans == {"beats": [], "remember": "x"}
    assert cost == pytest.approx((1000 * 0.10 + 2000 * 0.50) / 1e6)     # backend/data/llm_prices.json
    assert sent["cmd"][-1].startswith("docker exec -i ")
    assert "OPENAI_API_KEY" in sent["input"] and "timeout=180" in sent["input"]
    assert sent["timeout"] > w.OPENAI_TIMEOUT_S                          # the remote timeout fires first


def test_openai_ask_retries_a_relay_error_then_succeeds(monkeypatch):
    calls = []
    replies = [_proc({"relay_error": 500, "body": "busy"}), _proc(_answer({"beats": [], "remember": ""}))]
    monkeypatch.setattr(w.subprocess, "run", lambda *a, **k: calls.append(1) or replies[len(calls) - 1])
    monkeypatch.setattr(w.time, "sleep", lambda s: None)
    ans, _ = w.openai_ask("SYS", "FACTS", writer.SCHEMA, "gpt-6-luna")
    assert ans == {"beats": [], "remember": ""} and len(calls) == 2


def test_openai_ask_raises_after_all_tries(monkeypatch):
    def timeout(*a, **k):
        raise subprocess.TimeoutExpired("ssh", 1)

    monkeypatch.setattr(w.subprocess, "run", timeout)
    monkeypatch.setattr(w.time, "sleep", lambda s: None)
    with pytest.raises(RuntimeError, match="openai call failed"):
        w.openai_ask("SYS", "FACTS", writer.SCHEMA, "gpt-6-luna")


def test_ask_routes_by_model(monkeypatch):
    monkeypatch.setattr(w, "openai_ask", lambda *a: ("openai", None))
    monkeypatch.setattr(w, "claude_ask", lambda *a: ("claude", None))
    assert w.ask("s", "u", {}, "gpt-6-luna")[0] == "openai"
    assert w.ask("s", "u", {}, "claude-sonnet-5-5")[0] == "claude"
