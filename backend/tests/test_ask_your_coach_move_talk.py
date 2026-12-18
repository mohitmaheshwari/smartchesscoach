"""Ask your coach on Home 1, point 5 (ASK_YOUR_COACH_HOME1_scope.md, signed 17 Dec).

"Explain your move" goes through Home 2's own talk, open to every student,
while Home 2's page stays gated. Coach memory keeps the reading of what he
typed, never his words.
"""
import asyncio
import json
import sys
from pathlib import Path

import pytest
from fastapi import HTTPException

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from routes import home_two  # noqa: E402
from routes.auth import get_current_user  # noqa: E402
from routes.page_two import require_page_two  # noqa: E402
from services import coaching_relationship as cr  # noqa: E402
from services import home_two_student as h2  # noqa: E402
from tests.test_home_two_typed_answers import qd4  # noqa: E402

WORDS = "I was setting up mate on f2"


def test_typed_words_leave_and_their_reading_stays():
    one = qd4()
    turns = h2.reply_turns(one, "", WORDS)
    kept = h2.reading_only({"conversation_id": h2.conversation_id(one), "turn_id": h2.ASK,
                            "said": WORDS}, turns)
    assert "said" not in kept and kept["choice"] == "aim_mate"
    # a tapped answer is kept as it was: it holds no words
    tapped = {"turn_id": h2.ASK, "choice": "missed"}
    assert h2.reading_only(tapped, []) == tapped


class _Sessions:
    def __init__(self):
        self.saved = []

    async def update_one(self, query, update, upsert=False):
        self.saved.append(update["$set"])


class _DB:
    def __init__(self):
        self.reflection_sessions = _Sessions()


def _answer(keep_words):
    one = qd4()

    async def again(*a, **k):
        return one

    async def memory(*a, **k):
        return None, 0

    was = (h2._the_moment_again, h2.memory_of_move)
    h2._the_moment_again, h2.memory_of_move = again, memory
    db = _DB()
    try:
        out = asyncio.run(h2.answer(db, "u1", {"conversation_id": h2.conversation_id(one),
                                               "turn_id": h2.ASK, "said": WORDS},
                                    keep_words=keep_words))
    finally:
        h2._the_moment_again, h2.memory_of_move = was
    return out, db.reflection_sessions.saved


def test_the_home_one_answer_keeps_no_words():
    out, saved = _answer(keep_words=False)
    assert out["turns"]                               # he still gets the coach's reply
    assert saved and WORDS not in json.dumps(saved, default=str)
    assert saved[0]["payload"]["choice"] == "aim_mate"
    # He typed: the row says so (9G-R148 gate), and keeps no words for it,
    # so a reload never shows a tap he did not make.
    assert saved[0]["coaching"]["input_mode"] == "typed"
    assert saved[0]["answer"] == ""
    assert saved[0]["payload"].get("typed") is True


def test_home_two_still_keeps_them_as_before():
    _, saved = _answer(keep_words=True)
    assert saved[0]["payload"]["said"] == WORDS


def _deps(path, method):
    route = next(r for r in home_two.router.routes if r.path == path and method in r.methods)
    return {d.call for d in route.dependant.dependencies}


def test_the_move_talk_is_open_and_home_two_stays_gated():
    assert require_page_two in _deps("/home-2/talk", "GET")
    assert require_page_two in _deps("/home-2/talk/answer", "POST")
    for path, method in (("/home-2/move-talk", "GET"), ("/home-2/move-talk/answer", "POST")):
        deps = _deps(path, method)
        assert get_current_user in deps and require_page_two not in deps, path


def test_coach_memory_names_the_box_as_the_surface():
    assert cr.home_surface(cr.HOME_CHAT) == "home_chat"
    recorded = []

    async def record(db, user_id, topic, event, surface, **kw):
        recorded.append((event, surface, kw.get("answer")))

    async def record_once(db, user_id, topic, event, surface, **kw):
        recorded.append((event, surface, None))

    async def nothing(*a, **k):
        return None

    async def topic(*a, **k):
        return "piece_safety"

    was = (cr.record, cr.record_once, cr._ensure_discovered, cr.topic_for_move)
    cr.record, cr.record_once, cr._ensure_discovered, cr.topic_for_move = record, record_once, nothing, topic
    try:
        one = qd4()
        turns = h2.reply_turns(one, "", WORDS)
        payload = {"conversation_id": h2.conversation_id(one), "turn_id": h2.ASK, "said": WORDS}
        asyncio.run(cr.home_answered(None, "u1", payload, turns, surface=cr.HOME_CHAT))
    finally:
        cr.record, cr.record_once, cr._ensure_discovered, cr.topic_for_move = was
    assert ("responded", "home_chat", "aim_mate") in recorded
    assert ("discussed", "home_chat", None) in recorded


def test_only_a_talk_about_his_own_move_is_answered():
    class U:
        user_id = "u1"
    with pytest.raises(HTTPException) as err:
        asyncio.run(home_two.post_move_talk_answer({"conversation_id": "practice_a"}, U()))
    assert err.value.status_code == 409
