"""Ask your coach on the GAME REVIEW page is off unless the switch says on.

The coordinator held the release for this (22 Dec): without a switch the
merge turns the chat on for every student on every game review, and the last
measured run was 7 wrong in 110 with the rerun not done.

Two things are locked here: the default is OFF, and Play with Coach's own
chat is NOT gated by this switch.
"""
import os
import re
import sys
from pathlib import Path

import pytest

BACKEND_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_ROOT.parent
sys.path.insert(0, str(BACKEND_ROOT))

from routes.coach_play import ASK_YOUR_COACH_FLAG, ask_your_coach_on  # noqa: E402


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    monkeypatch.delenv(ASK_YOUR_COACH_FLAG, raising=False)


def test_a_missing_switch_means_off():
    """The dangerous default. A variable nobody set must never open it."""
    assert ask_your_coach_on() is False


def test_the_off_values_are_off(monkeypatch):
    for value in ("0", "false", "no", "off", "", "  ", "nonsense"):
        monkeypatch.setenv(ASK_YOUR_COACH_FLAG, value)
        assert ask_your_coach_on() is False, value


def test_the_on_values_are_on(monkeypatch):
    for value in ("1", "true", "TRUE", "yes", "on", " On "):
        monkeypatch.setenv(ASK_YOUR_COACH_FLAG, value)
        assert ask_your_coach_on() is True, value


def test_it_is_read_at_call_time_not_at_import(monkeypatch):
    """So a deploy that changes the variable needs no code change, and a test
    that sets it does not depend on import order."""
    assert ask_your_coach_on() is False
    monkeypatch.setenv(ASK_YOUR_COACH_FLAG, "1")
    assert ask_your_coach_on() is True
    monkeypatch.delenv(ASK_YOUR_COACH_FLAG)
    assert ask_your_coach_on() is False


@pytest.mark.parametrize("compose", ("docker-compose.yml", "docker-compose.prod.yml"))
def test_both_compose_files_pass_the_switch_and_default_it_off(compose):
    """The repo has shipped three flags the code read and compose never
    passed. A flag the container never receives is not a flag."""
    text = (REPO_ROOT / compose).read_text(encoding="utf-8")
    line = [ln.strip() for ln in text.splitlines()
            if ASK_YOUR_COACH_FLAG in ln and not ln.strip().startswith("#")]
    assert line, f"{compose} never passes {ASK_YOUR_COACH_FLAG}"
    assert len(line) == 1, line
    # Default must be the off value, so an unset server variable stays closed.
    assert re.search(r":-0\}", line[0]), line[0]


def test_the_review_path_is_gated_and_play_with_coach_is_not():
    """The switch sits inside `game_id and not session_id` -- the review
    branch -- so a student playing with the coach still has their chat."""
    src = (BACKEND_ROOT / "routes" / "coach_play.py").read_text(encoding="utf-8")
    body = src[src.index("if game_id and not session_id:"):]
    guard = body[:body.index("_reviewed_position")]
    assert "ask_your_coach_on()" in guard, "the review branch is not gated"

    # And the gate is nowhere near the session (Play with Coach) branch.
    session_branch = src[src.index("if session_id:"):]
    session_branch = session_branch[:session_branch.index("if coach_chat.too_many")]
    assert "ask_your_coach_on" not in session_branch


def test_off_the_probe_is_a_404_so_the_page_shows_nothing(monkeypatch):
    """404, not 403: the page treats it as "not here" and renders no chat."""
    import asyncio

    from fastapi import HTTPException

    from routes.coach_play import coach_chat_available

    monkeypatch.delenv(ASK_YOUR_COACH_FLAG, raising=False)
    with pytest.raises(HTTPException) as caught:
        asyncio.run(coach_chat_available(user=None))
    assert caught.value.status_code == 404

    monkeypatch.setenv(ASK_YOUR_COACH_FLAG, "1")
    assert asyncio.run(coach_chat_available(user=None)) == {"available": True}
