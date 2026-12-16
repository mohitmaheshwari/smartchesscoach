"""The Lesson 1 seed writes to a local database only."""

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from scripts.seed_punish_lesson import game_ids, local_only  # noqa: E402


@pytest.mark.parametrize("url", ["mongodb://127.0.0.1:27317", "mongodb://localhost:27027/cohort",
                                 "mongodb://u:p@127.0.0.1:27317/x"])
def test_local_urls_pass(url):
    assert local_only(url) == url


@pytest.mark.parametrize("url", ["mongodb://200.97.184.11:27017", "mongodb://127.0.0.1:1,10.0.0.5:2",
                                 "mongodb+srv://cluster.example.net", "mongodb://u:p@db.example.com/x"])
def test_anything_else_is_refused(url):
    with pytest.raises(SystemExit):
        local_only(url)


def test_game_ids_come_from_the_step_pointers():
    lesson = {"steps": [{"delivery": {"game_id": "G2"}}, {"delivery": {"game_id": "G1"}},
                        {"delivery": {"game_id": "G2"}}, {"delivery": {}}]}
    assert game_ids(lesson) == ["G1", "G2"]
