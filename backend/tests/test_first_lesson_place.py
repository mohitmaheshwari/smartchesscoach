"""A new student who closes the page while their first game is being read is
brought back to it, on any device, once. Nobody else is.

Run: python -m pytest backend/tests/test_first_lesson_place.py
"""
import asyncio
import os
import sys
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from routes import settings  # noqa: E402

ME = SimpleNamespace(user_id="u1", role="user")
READING = {"scene": "reading", "game_id": "g1", "was_loss": True, "found": 12}


class Users:
    def __init__(self, **account):
        self.doc = {"user_id": "u1", "chess_com_username": "x", **account}

    async def find_one(self, query, projection=None):
        # Only what was asked for, as Mongo does it.
        keep = [k for k, v in (projection or {}).items() if v]
        return {k: self.doc[k] for k in keep if k in self.doc} if keep else dict(self.doc)

    async def update_one(self, query, update):
        self.doc.update(update["$set"])


class Counted:
    def __init__(self, n):
        self.n = n

    async def count_documents(self, query):
        return self.n


@pytest.fixture
def account(monkeypatch):
    def make(read=0, coached=0, **fields):
        db = SimpleNamespace(users=Users(**fields), game_analyses=Counted(read),
                             coach_sessions=Counted(coached))
        monkeypatch.setattr(settings, "db", db)
        return db
    return make


def status():
    return asyncio.run(settings.get_onboarding_status(ME))


def save(**body):
    asyncio.run(settings.update_profile_settings(
        settings.ProfileSettingsRequest(**body), ME))


def test_what_the_page_saves_is_what_another_device_gets(account):
    account()
    save(still_in_lesson=True, player_motivation="get_stronger", first_lesson=READING)
    assert status()["lesson"] == {**READING, "motivation": "get_stronger", "level": None}


@pytest.mark.parametrize("scene", settings.FIRST_GAME_SCENES)
def test_a_game_read_while_they_were_away_still_gets_shown(account, scene):
    account(read=30, first_lesson={**READING, "scene": scene})
    assert status()["needs_onboarding"] is True


def test_leaving_the_lesson_ends_it_for_good(account):
    db = account(read=1, first_lesson=READING)
    save()                                  # how every way out saves
    assert db.users.doc["onboarding_completed"] is True
    assert status() == {"needs_onboarding": False,
                        "finished_at": db.users.doc["onboarding_completed_at"]}


OLD = "2026-11-01T10:00:00+00:00"      # made before the lesson saved a place
NEW = "2026-12-12T10:00:00+00:00"      # made after it


@pytest.mark.parametrize("fields", [
    {"read": 5, "created_at": OLD},                          # before this existed
    {"read": 5, "first_lesson": {"scene": "why"}},           # no game chosen
    {"read": 5, "first_lesson": {"scene": "reading"}},
    {"read": 5, "coached": 1, "first_lesson": READING},      # gone on to play
    {"onboarding_completed": True, "first_lesson": READING},
])
def test_nobody_else_is_pulled_back(account, fields):
    account(**fields)
    assert status() == {"needs_onboarding": False}


def test_saving_a_place_does_not_finish_the_lesson(account):
    db = account()
    save(still_in_lesson=True, first_lesson={"scene": "why"})
    assert "onboarding_completed" not in db.users.doc


def test_only_a_real_scene_is_kept():
    with pytest.raises(ValidationError):
        settings.FirstLessonPlace(scene="anything")


# An account made after we started saving a place, with games and no place at
# all, was half-connected: the name went in and the browser closed before the
# first game was picked. It used to count as activated and go to /home.

def test_an_interrupted_new_account_is_brought_back(account):
    account(read=9, created_at=NEW)
    assert status() == {"needs_onboarding": True, "reason": "lesson_never_started"}


def test_an_old_account_with_games_is_left_alone(account):
    account(read=9, created_at=OLD)
    assert status() == {"needs_onboarding": False}


def test_a_new_account_that_skipped_the_welcome_is_left_alone(account):
    db = account(read=0, created_at=NEW)
    save()                                  # closing or skipping saves this way
    assert db.users.doc["onboarding_completed"] is True
    db.game_analyses.n = 9                  # their games land afterwards
    assert status()["needs_onboarding"] is False


def test_a_new_account_that_finished_the_lesson_is_left_alone(account):
    db = account(read=9, created_at=NEW, first_lesson=READING)
    save()                                  # finishing saves the same way
    assert status()["needs_onboarding"] is False
    assert db.users.doc["onboarding_completed"] is True


def test_a_name_that_was_never_linked_is_not_called_interrupted(account):
    # No name, no games: the ordinary brand-new student, who gets the connect
    # form on purpose. The reason must stay the one the page already knows.
    db = account(read=9, created_at=NEW)
    db.users.doc.pop("chess_com_username")
    assert status() == {"needs_onboarding": False}


@pytest.mark.parametrize("made", [None, "", "not a date", 12345])
def test_an_unreadable_sign_up_date_never_pulls_anyone_back(account, made):
    account(read=9, created_at=made)
    assert status() == {"needs_onboarding": False}


def test_a_real_datetime_sign_up_date_is_read_too(account):
    from datetime import datetime, timezone
    account(read=9, created_at=datetime(2026, 12, 12, tzinfo=timezone.utc))
    assert status()["reason"] == "lesson_never_started"
    account(read=9, created_at=datetime(2026, 12, 12))        # no zone stored
    assert status()["reason"] == "lesson_never_started"
