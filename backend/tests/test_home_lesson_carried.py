"""A game opened from Home 2's "Play a game" works on the lesson Home 2 taught.

Tester, 14 Dec: Home 2 taught one thing and the game it opened worked on
another ("can they take the piece you just moved"). Coordinator, 14 Dec,
option A: the link carries a key from Home 2's own list; the game says that
lesson; the saved focus, the scoreboard and the progress records are untouched;
the destination-safety checkpoint stays quiet unless the lesson is piece safety.
"""
import copy
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from coach_play import coach_game_session as cgs  # noqa: E402
from services import home_two_student as h2  # noqa: E402
from services import moment_reason as mr  # noqa: E402
from services.analysis_completion_evidence import (  # noqa: E402
    DESTINATION_SAFETY_QUALITY_ID,
)

PRIMARY = {
    "focus_id": "f1",
    "instruction_id": "i1",
    "detector_quality_id": DESTINATION_SAFETY_QUALITY_ID,
    "topic_key": "piece_safety",
    "label": "Piece safety",
    "instruction_text": "After choosing your move, ask: can they take the piece I just moved?",
}
CONTEXT = {"context_id": "c1", "primary_focus": PRIMARY, "state": "focused"}


def test_every_lesson_has_one_key_and_words_from_the_constants():
    lessons = h2._lesson_list()
    keys = [key for key, _, _ in lessons]
    assert len(keys) == len(set(keys))
    for key, text, label in lessons:
        found = h2.lesson_for(key)
        assert found["instruction_text"] == text and found["label"] == label
    # The words are Home 2's own, not a copy.
    assert h2.lesson_for("their_checks")["instruction_text"] is mr.CHECK_HABIT
    assert h2.lesson_for("piece")["piece_safety"] is True
    assert h2.lesson_for("captures")["piece_safety"] is False


def test_a_key_not_on_the_list_is_nothing():
    for key in (None, "", "Before you move, say anything", 7, ["piece"], "PIECE"):
        assert h2.lesson_for(key) is None


def test_the_link_carries_the_key_of_the_lesson_said():
    mate = {"mate": {"back_rank": True}}
    assert h2._play_href(mate) == "/play-with-coach-2?lesson=back_rank"
    reason = {"reason": {"habit": mr.CAPTURE_HABIT}}
    assert h2._play_href(reason) == "/play-with-coach-2?lesson=captures"
    assert h2.lesson_key(reason) == "captures"
    assert h2._play_href({"pattern": "missed_fork"}) == "/play-with-coach-2?lesson=general"


def test_the_game_says_the_lesson_and_keeps_the_focus():
    lesson = h2.lesson_for("their_checks")
    before = copy.deepcopy(CONTEXT)
    shown = cgs.show_home_lesson(CONTEXT, lesson)
    assert shown["primary_focus"]["instruction_text"] == mr.CHECK_HABIT
    assert shown["primary_focus"]["label"] == "The checks your opponent can give next"
    # What the opponent and the records read is the same focus.
    assert shown["primary_focus"]["focus_id"] == "f1"
    assert shown["primary_focus"]["topic_key"] == "piece_safety"
    assert CONTEXT == before                      # the saved copy is untouched


def test_an_ordinary_game_is_unchanged():
    assert cgs.show_home_lesson(CONTEXT, None) is CONTEXT
    assert cgs.show_home_lesson(None, None) is None


def test_a_student_with_no_focus_still_hears_the_lesson():
    lesson = h2.lesson_for("their_checks")
    for context in (None, {"context_id": "c2", "primary_focus": None}):
        shown = cgs.show_home_lesson(context, lesson)["primary_focus"]
        assert shown["instruction_text"] == mr.CHECK_HABIT
        assert shown["label"] == "The checks your opponent can give next"
        # Nothing that would make it look like a checked focus.
        assert "instruction_id" not in shown and "focus_id" not in shown


def test_the_checkpoint_runs_only_for_the_piece_safety_lesson():
    assert cgs.checkpoint_may_run(PRIMARY, None) is True
    assert cgs.checkpoint_may_run(PRIMARY, h2.lesson_for("piece")) is True
    assert cgs.checkpoint_may_run(PRIMARY, h2.lesson_for("their_checks")) is False
    assert cgs.checkpoint_may_run({}, h2.lesson_for("piece")) is False


def test_the_session_keeps_the_lesson_and_the_student_sees_it():
    session = cgs.CoachGameSession(
        session_id="s1", user_id="u1", status=cgs.SessionStatus.ACTIVE, user_color="white",
        coaching_context=copy.deepcopy(CONTEXT),
        home_lesson=h2.lesson_for("captures"))
    stored = session.to_dict()
    assert stored["home_lesson"]["key"] == "captures"
    assert stored["coaching_context"]["primary_focus"]["instruction_text"] == PRIMARY["instruction_text"]
    seen = session.to_public_dict()["coaching_context"]["primary_focus"]
    assert seen["instruction_text"] == mr.CAPTURE_HABIT
    # Read back from the database it is the same session.
    again = cgs.CoachGameSession.from_dict(dict(stored))
    assert again.home_lesson["key"] == "captures"


def test_an_ordinary_session_has_no_lesson_field():
    session = cgs.CoachGameSession(
        session_id="s2", user_id="u1", status=cgs.SessionStatus.ACTIVE, user_color="white",
        coaching_context=copy.deepcopy(CONTEXT))
    assert "home_lesson" not in session.to_dict()
    seen = session.to_public_dict()["coaching_context"]["primary_focus"]
    assert seen["instruction_text"] == PRIMARY["instruction_text"]
