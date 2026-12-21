"""Play with Coach 2 has its own switch (Part B, Mohit 21 Dec 2026 through the
coordinator): PLAY_WITH_COACH_2_FOR_ALL opens version 2 to every account and
nothing else on page 2. Off by default, so the old page stays for students."""
import asyncio
import os
import pathlib
import sys
import types

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from fastapi import HTTPException

from routes.page_two import get_page_two, require_page_two, require_play_two
from services.page_two import page_two_on, play_two_for_all, play_two_on

ROOT = pathlib.Path(__file__).resolve().parents[2]


def who(email):
    return types.SimpleNamespace(email=email, user_id="u", role="user")


STUDENT = who("student@example.com")


@pytest.fixture
def switch(monkeypatch):
    monkeypatch.delenv("PLAY_WITH_COACH_2_FOR_ALL", raising=False)
    monkeypatch.setenv("PAGE_TWO_EMAILS", "listed@example.com")
    return lambda value: monkeypatch.setenv("PLAY_WITH_COACH_2_FOR_ALL", value)


def test_it_is_off_by_default(switch):
    assert play_two_for_all() is False
    assert play_two_on(STUDENT) is False
    assert play_two_on(who("listed@example.com")) is True


@pytest.mark.parametrize("value", ["1", "true", "YES", " on "])
def test_on_opens_version_two_to_a_student(switch, value):
    switch(value)
    assert play_two_on(STUDENT) is True


@pytest.mark.parametrize("value", ["0", "", "false", "no", "all"])
def test_anything_else_leaves_it_off(switch, value):
    switch(value)
    assert play_two_on(STUDENT) is False


def test_on_leaves_the_other_page_two_pages_shut(switch):
    switch("1")
    assert page_two_on(STUDENT) is False
    with pytest.raises(HTTPException) as shut:
        asyncio.run(require_page_two(STUDENT))
    assert shut.value.status_code == 404


def test_the_answer_lists_only_play_2_for_a_student(switch):
    assert asyncio.run(get_page_two(STUDENT)) == {"on": False, "pages": [], "play_two_for_all": False}
    switch("1")
    assert asyncio.run(get_page_two(STUDENT)) == {"on": False, "pages": ["play_2"], "play_two_for_all": True}


def test_the_answer_for_a_listed_account_is_unchanged(switch):
    got = asyncio.run(get_page_two(who("listed@example.com")))
    assert got["on"] is True and "home_2" in got["pages"] and "play_2" in got["pages"]


def test_the_version_two_gate_follows_the_switch(switch):
    with pytest.raises(HTTPException) as shut:
        asyncio.run(require_play_two(STUDENT))
    assert shut.value.status_code == 404
    switch("1")
    assert asyncio.run(require_play_two(STUDENT)) is STUDENT


def test_both_version_two_doors_in_coach_play_ask_the_switch():
    src = (ROOT / "backend" / "routes" / "coach_play.py").read_text(encoding="utf8")
    welcome = src[src.index("async def get_coach_welcome"):][:600]
    assert "require_play_two(user)" in welcome and "require_page_two" not in welcome
    start = src[src.index('pwc2 = bool(request.get("pwc2"))'):][:400]
    assert "require_play_two(user)" in start and "require_page_two" not in start


@pytest.mark.parametrize("name", ["docker-compose.yml", "docker-compose.prod.yml"])
def test_compose_passes_the_switch_and_keeps_it_off(name):
    text = (ROOT / name).read_text(encoding="utf8")
    assert "- PLAY_WITH_COACH_2_FOR_ALL=${PLAY_WITH_COACH_2_FOR_ALL:-0}" in text
