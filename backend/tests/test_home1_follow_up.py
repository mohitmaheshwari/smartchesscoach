"""Home 1's "did it hold?" line (home_two_student.follow_up_line), 9G, 17 Dec.

The words are fixed and carry no numbers (published text rule); the move is
the stored chance; nothing shows unless the pick is a follow-up."""
import re

import pytest

from services import home_two_student as hts


def _nxt(pick, moment=None, also=None, key="opponent_threats", verdict="applied"):
    return {"pick": pick, "topic": {"key": key}, "moment": moment, "also": also,
            "evidence": {"verdict": verdict}, "same_visit": False}


GOOD = {"game_id": "g1", "ply": 14, "move_number": 7, "outcome": "handled", "fen_before": "f", "move_san": "Kd2"}
MISS = {"game_id": "g2", "ply": 22, "move_number": 11, "outcome": "missed", "fen_before": "f", "move_san": "Ke2"}


def test_held_partly_not_yet_each_say_something_different():
    held = hts.follow_up_line(_nxt("follow_up_applied", GOOD))
    partly = hts.follow_up_line(_nxt("follow_up_applied", GOOD, MISS, verdict="mixed"))
    not_yet = hts.follow_up_line(_nxt("follow_up_repeated", MISS, verdict="repeated"))
    assert [x["state"] for x in (held, partly, not_yet)] == ["held", "partly", "not_yet"]
    assert len({x["text"] for x in (held, partly, not_yet)}) == 3
    assert held["text"].startswith("Yes. Since we talked about answering their threats,")
    # The link goes to the move the words are about.
    assert held["href"] == "/game/g1?move=7"
    assert partly["href"] == "/game/g2?move=11" and not_yet["href"] == "/game/g2?move=11"
    for x in (held, partly, not_yet):
        assert x["question"] == "Did it hold?"
        assert not re.search(r"\d", x["text"] + x["link"])     # no numbers in the words


def test_no_follow_up_no_line():
    for pick in ("teaching_moment", "objective_moment", "good_decision", "look_back", "teach_new"):
        assert hts.follow_up_line(_nxt(pick, GOOD)) is None
    assert hts.follow_up_line(_nxt("follow_up_applied", None)) is None


def test_a_topic_with_no_title_still_reads():
    line = hts.follow_up_line(_nxt("follow_up_repeated", MISS, key="lesson:theme:fork"))
    assert line["text"].startswith("Not yet. Since we last talked,")


def test_a_move_with_no_number_links_to_the_game():
    line = hts.follow_up_line(_nxt("follow_up_repeated", {**MISS, "move_number": None}))
    assert line["href"] == "/game/g2"


@pytest.mark.asyncio
async def test_follow_up_never_raises(monkeypatch):
    from services import coaching_relationship as cr

    async def boom(*a, **k):
        raise RuntimeError("db down")

    monkeypatch.setattr(cr, "next_conversation", boom)
    assert await hts.home_follow_up(None, "u") is None


@pytest.mark.asyncio
async def test_follow_up_passes_view_as_and_time_zone(monkeypatch):
    from services import coaching_relationship as cr
    seen = {}

    async def fake(db, user_id, write=True, tz_name=None):
        seen.update(write=write, tz=tz_name)
        return _nxt("follow_up_repeated", MISS)

    monkeypatch.setattr(cr, "next_conversation", fake)
    line = await hts.home_follow_up(None, "u", write=False, tz="Asia/Kolkata")
    assert seen == {"write": False, "tz": "Asia/Kolkata"} and line["state"] == "not_yet"
