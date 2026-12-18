"""Ask your coach on Home 1, point 4 (ASK_YOUR_COACH_HOME1_scope.md, signed 17 Dec).

"New: the coach's briefing gets one line from the last stored explanation.
Then the next chat or talk can say 'last time you told me you were short of
time'." Only the reading is stored and told, never his sentence.
"""
import asyncio
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services import coach_chat as cc  # noqa: E402
from services import coaching_relationship as cr  # noqa: E402
from services import home_two_student as h2  # noqa: E402
from services import objective_reading  # noqa: E402
from services.coaching_conversation import StudentContext  # noqa: E402
from services.coaching_conversation_runtime import REFLECTION_KIND, build_student_context  # noqa: E402
from services.student_briefing import explanation_reading, student_briefing  # noqa: E402
from tests.test_home_two_typed_answers import qd4  # noqa: E402


@pytest.mark.parametrize("answer,explanation,words", [
    ("aim_escape", None, "a plan of his own"),
    ("plan", None, "a plan of his own"),
    ("missed_threat", None, "did not see what their move threatened"),
    ("missed", {"code": "did_not_see", "clock_record": None}, "did not see it at the time"),
    ("saw", None, "saw it and weighed it"),
    ("unsure", None, "not sure"),
    ("time", {"code": "clock", "clock_record": "backs"}, "his clock agrees"),
    ("time", {"code": "clock", "clock_record": "disagrees"}, "still had time left"),
    ("unread", {"code": "clock", "clock_record": "none"}, "not recorded"),
])
def test_each_answer_has_one_plain_reading(answer, explanation, words):
    reading = explanation_reading(answer, explanation)
    assert words in reading
    # no board may be there to check it: no piece, no square, no number
    assert not re.search(r"\b(?:queen|rook|bishop|knight|pawn|king)\b|\b[a-h][1-8]\b|\d", reading)


def test_nothing_is_said_for_an_answer_we_could_not_read():
    assert explanation_reading("unread") is None
    assert explanation_reading("aim_whatever_unknown_kind_xx") is not None    # aim_* is a plan
    assert explanation_reading("zzz") is None


# ---------------------------------------------------- stored on the talk's row

class _Rows:
    def __init__(self, rows=()):
        self.rows = list(rows)
        self.updates = []

    async def update_one(self, query, update, upsert=False):
        self.updates.append((query, update))

    def find(self, *a, **k):
        rows = self.rows

        class Cursor:
            def sort(self, *a, **k):
                return self

            def limit(self, *a, **k):
                return self

            def __aiter__(self):
                self._it = iter(rows)
                return self

            async def __anext__(self):
                try:
                    return next(self._it)
                except StopIteration:
                    raise StopAsyncIteration

        return Cursor()


class _TalkDB:
    def __init__(self, rows=()):
        self.reflection_sessions = _Rows(rows)

    def __getattr__(self, name):
        raise RuntimeError(f"not in this test: {name}")

    def __getitem__(self, name):
        raise RuntimeError(f"not in this test: {name}")


def test_the_reading_is_kept_on_the_talks_own_row_and_his_words_are_not():
    async def reading(*a, **k):
        return {"code": "clock", "clock_record": "disagrees"}

    async def nothing(*a, **k):
        return None

    async def topic(*a, **k):
        return "piece_safety"

    was = (cr.record, cr.record_once, cr._ensure_discovered, cr.topic_for_move,
           objective_reading.read_explanation)
    cr.record, cr.record_once, cr._ensure_discovered, cr.topic_for_move = nothing, nothing, nothing, topic
    objective_reading.read_explanation = reading
    db = _TalkDB()
    try:
        one = qd4()
        cid = h2.conversation_id(one)
        words = "I saw it but I only had a few seconds"
        payload = {"conversation_id": cid, "turn_id": h2.ASK, "said": words}
        asyncio.run(cr.home_answered(db, "u1", payload, h2.reply_turns(one, "", words),
                                     surface=cr.HOME_CHAT))
    finally:
        (cr.record, cr.record_once, cr._ensure_discovered, cr.topic_for_move,
         objective_reading.read_explanation) = was
    (query, update), = db.reflection_sessions.updates
    assert query == {"reflection_id": f"home_2_{cid}_{h2.ASK}_u1"}
    assert update == {"$set": {"coaching.explanation": {"code": "clock", "clock_record": "disagrees"}}}
    assert words not in repr(update)


# ------------------------------------------------ told in the coach's briefing

def _row(choice, explanation=None, about="the move Bc5", when=1):
    coaching = {"about": about, "input_mode": "tapped", "student_option": choice}
    if explanation:
        coaching["explanation"] = explanation
    return {"reflection_kind": REFLECTION_KIND, "surface": "home_2", "user_id": "u1",
            "created_at": when, "coaching": coaching}


def test_the_coach_is_told_the_reading_not_the_code():
    rows = [_row("time", {"code": "clock", "clock_record": "backs"}, when=2),
            _row("aim_escape", about="the move Nf3", when=1)]
    student = asyncio.run(build_student_context(_TalkDB(rows), "u1"))
    readings = [a.get("reading") for a in student.past_answers]
    assert readings[0].startswith("he said the clock rushed him")
    told = student_briefing(student)
    assert "HE TOLD US last time, about the move Bc5" in told
    assert told.count("HE TOLD US last time") == 1                 # the newest only
    assert "aim_escape" not in told and '"time"' not in told


def test_a_typed_answer_on_home_two_is_still_his_words():
    rows = [_row("I wanted to trade queens")]
    student = asyncio.run(build_student_context(_TalkDB(rows), "u1"))
    assert student.past_answers[0]["said"] == "I wanted to trade queens"


def test_unread_tells_the_coach_nothing():
    student = asyncio.run(build_student_context(_TalkDB([_row("unread")]), "u1"))
    assert not student.past_answers


def test_the_chat_may_now_say_last_time_you_told_me():
    told = StudentContext(past_answers=({"reading": "he did not see what their move threatened",
                                         "about": "the move Bc5"},))
    plain = StudentContext()
    text = "Last time you told me you did not see what their move threatened. Ask what it was for."
    assert "invented_memory" not in [v["check"] for v in cc.student_violations(
        text, briefing=student_briefing(told), question="What should I work on?")]
    assert "invented_memory" in [v["check"] for v in cc.student_violations(
        text, briefing=student_briefing(plain), question="What should I work on?")]


def test_the_move_he_told_us_about_may_be_named_with_no_board():
    # Loop check, 17 Dec (model on): "Yes, you told me that with d4, you didn't
    # see what your opponent's move threatened." was refused as no_board, and
    # the retry opened "I don't know that yet". The move is in the briefing.
    told = StudentContext(past_answers=({"reading": "he did not see what their move threatened",
                                         "about": "the move d4"},))
    briefing = student_briefing(told)
    ok = "Yes, you told me that with d4, you didn't see what your opponent's move threatened."
    got = [v["check"] for v in cc.violations_in(ok, question="Do you remember?", briefing=briefing,
                                                facts=None, read=None, pos=None, reveal=True)]
    assert "no_board" not in got and "move_not_evaluated" not in got, got
    # A move the briefing does not carry is still checked.
    other = "You told me that with Nf3 you didn't see their threat."
    got = [v["check"] for v in cc.violations_in(other, question="Do you remember?",
                                                briefing=briefing, facts=None, read=None,
                                                pos=None, reveal=True)]
    assert got, got
