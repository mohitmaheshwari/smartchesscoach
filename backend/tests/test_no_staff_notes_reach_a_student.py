"""A student never reads our notes about our own bookkeeping.

2026-12-10: a student pressed "Remind me what to check" in Play with Coach and
was answered "This focus is verified, but it does not yet have a verified
instruction. No teaching claim has been invented." Home and Training printed
the same line. Games already under way had a copy of it saved.
"""
import ast
import asyncio
import copy
import re
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

from services import focus_bridge
from services.focus_bridge import (
    COACHING_CONTEXT_SURFACES,
    RECHECKING_GAMES_MESSAGE,
    _no_focus_context,
    build_coaching_context,
    student_view_of_context,
)
from services.unified_pwc_coaching import (
    answer_unified_help,
    build_unified_postgame_summary,
)

STAFF_WORDS = re.compile(
    r"verified|teaching claim|invented|\bevidence\b|improvement is not claimed"
    r"|not locked|comparable|\d% critical|missed tactic",
    re.I,
)
OLD_NOTES = (
    "This focus is verified, but it does not yet have a verified "
    "instruction. No teaching claim has been invented.",
    "Your instruction is ready. Improvement is not claimed until "
    "comparable later-game evidence exists.",
    "We have comparable decisions, but the improvement rule is not locked "
    "yet. No progress claim has been made.",
    "No comparable decision evidence since this focus started.",
)
QUALITY = "gap:missed_tactic:missed_mate"


def _sentences(value):
    """Everything in a payload a person could read: codes have no spaces."""
    if isinstance(value, dict):
        for item in value.values():
            yield from _sentences(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _sentences(item)
    elif isinstance(value, str) and " " in value.strip():
        yield value


def assert_readable(payload):
    for sentence in _sentences(payload):
        assert not STAFF_WORDS.search(sentence), sentence


def _saved(note=OLD_NOTES[0], label="Missed Tactic", **changes):
    """What a game started on 9 December 2026 is still carrying."""
    context = {
        "schema_version": "coaching_context.v1",
        "state": "evidence_pending",
        "primary_focus": {
            "focus_id": "f1",
            "topic_key": "missed_tactic",
            "label": label,
            "instruction_id": None,
            "instruction_text": None,
            "instruction_version": None,
            "detector_quality_id": QUALITY,
        },
        "supporting_focuses": [
            {"topic_key": "king_safety", "label": "King safety (62% critical)"},
        ],
        "evidence": {
            "eligibility": "verified_focus_missing_instruction",
            "verdict": "measurement_pending",
            "message": note,
        },
        "next_action": {
            "type": "review", "href": "/lab", "label": "Review the evidence",
        },
    }
    context.update(changes)
    return context


class _Users:
    async def find_one(self, *_args, **_kwargs):
        return {"role": "admin"}


class _Games:
    async def count_documents(self, *_args, **_kwargs):
        return 40


class _Rows:
    def find(self, *_args, **_kwargs):
        return self

    async def to_list(self, length=None):
        return []


class _DB:
    users, games, move_observations = _Users(), _Games(), _Rows()


@pytest.fixture
def build(monkeypatch):
    monkeypatch.setenv("COACHING_CONTEXT_V1_ENABLED", "true")
    import services.complete_coaching_access as access
    import services.detector_quality as quality

    class _Off:
        enabled = False

    async def no_access(*_args, **_kwargs):
        return _Off()

    monkeypatch.setattr(access, "get_complete_coaching_access", no_access)
    monkeypatch.setattr(quality, "is_authorized", lambda *_args: True)

    def run(focus, *, surface, objective=None, pic=None):
        async def focus_of(*_args, **_kwargs):
            return focus

        async def objective_of(*_args, **_kwargs):
            return objective

        async def pic_of(*_args, **_kwargs):
            return pic

        monkeypatch.setattr(focus_bridge, "get_active_focus_bundle", focus_of)
        monkeypatch.setattr(focus_bridge, "_objective_for", objective_of)
        monkeypatch.setattr(focus_bridge, "get_pic_focus_projection", pic_of)
        return asyncio.run(build_coaching_context(
            _DB(), "u1", surface=surface, game_id="g1"))

    return run


@pytest.mark.parametrize("surface", sorted(COACHING_CONTEXT_SURFACES))
@pytest.mark.parametrize("topic", [
    "piece_safety", "missed_tactic", "king_safety", "time_management",
    "pawn_structure",
])
@pytest.mark.parametrize("instruction", [None, "Ask: can they take this piece?"])
def test_every_focus_on_every_page(build, surface, topic, instruction):
    context = build({
        "focus_id": "f1",
        "topic_key": topic,
        "topic_label": topic.replace("_", " ").title() + " (81% critical)",
        "detector_quality_id": QUALITY,
        "instruction_id": "i1" if instruction else None,
        "instruction_text": instruction,
        "runners_up": [{
            "topic": "endgame_technique",
            "coaching_label": "Endgame technique (62% critical)",
            "detector_quality_id": "gap:endgame_technique:x",
        }],
    }, surface=surface)

    assert context["primary_focus"]["label"]
    assert context["evidence"]["message"] is None
    assert_readable(context)


@pytest.mark.parametrize("surface", sorted(COACHING_CONTEXT_SURFACES))
@pytest.mark.parametrize("games", [0, 40, None])
def test_no_focus_on_every_page(surface, games):
    context = _no_focus_context(
        surface, "enabled", game_id="g1", analysed_games=games)
    assert context["evidence"]["message"]
    assert_readable(context)
    # Cleaning must not take the student's own message away.
    assert student_view_of_context(context) == context


def test_a_focus_handed_to_the_habit_keeps_the_habits_name(build):
    """A focus nothing can practise shows the habit's name over its words."""
    context = build(
        {"focus_id": "f1", "topic_key": "time_management",
         "topic_label": "Time management (90% critical)",
         "detector_quality_id": QUALITY},
        surface="coach_play",
        objective={"topic_key": "king_safety",
                   "title": "Answering threats to your king",
                   "what_to_do": "Look for their check.",
                   "chosen_from": "game_read"},
    )
    assert context["primary_focus"]["label"] == "Answering threats to your king"
    assert context["primary_focus"]["instruction_text"] == "Look for their check."


def test_the_games_are_being_rechecked_message_still_reaches_him(build):
    context = build(
        {"focus_id": "f1", "topic_key": "piece_safety", "topic_label": "x",
         "detector_quality_id": QUALITY, "instruction_id": "i1",
         "instruction_text": "Ask: can they take this piece?"},
        surface="home",
        pic={"evidence": {"verdict": "measurement_pending",
                          "message": RECHECKING_GAMES_MESSAGE}},
    )
    assert context["evidence"]["message"] == RECHECKING_GAMES_MESSAGE


# ── a game saved before today ───────────────────────────────────────────────

@pytest.mark.parametrize("note", OLD_NOTES)
@pytest.mark.parametrize("label", ["Missed Tactic", "Missed tactic (81% critical)"])
def test_a_saved_game_is_cleaned_and_its_copy_is_left_alone(note, label):
    saved = _saved(note, label)
    before = copy.deepcopy(saved)
    view = student_view_of_context(saved)

    assert saved == before
    assert_readable(view)
    assert view["primary_focus"]["label"] == "Spotting what you can win"
    assert view["primary_focus"]["instruction_text"]
    assert view["primary_focus"]["instruction_is_verified"] is False
    assert view["primary_focus"]["instruction_id"] is None
    assert view["supporting_focuses"][0]["label"] == "King safety"
    assert view["next_action"]["label"] == "Look at my games"
    assert student_view_of_context(view) == view


@pytest.mark.parametrize("empty", [None, {}])
def test_nothing_saved_is_left_alone(empty):
    assert student_view_of_context(empty) == empty


@pytest.mark.parametrize("note", OLD_NOTES)
def test_remind_me_what_to_check_in_a_saved_game(note):
    answer = asyncio.run(answer_unified_help(
        session_doc={"coaching_context": _saved(note)}, action="focus_check"))
    assert_readable(answer)
    assert "look for what you can win" in answer["answer"]


@pytest.mark.parametrize("context", [
    None,
    {},
    _saved(primary_focus={"topic_key": "pawn_structure", "label": "Pawn structure"}),
    _saved(state="no_focus", primary_focus=None),
])
def test_remind_me_with_nothing_to_remind_of_is_still_a_coach(context):
    answer = asyncio.run(answer_unified_help(
        session_doc={"coaching_context": context}, action="focus_check"))
    assert_readable(answer)
    assert answer["answer"].startswith("I haven’t picked one thing")


def test_the_end_of_a_saved_game():
    assert_readable(build_unified_postgame_summary(session_doc={
        "game_mode": "coach", "coaching_context": _saved(),
        "coaching_decisions": [],
    }))


def test_the_saved_game_sent_to_the_browser():
    from coach_play.coach_game_session import public_session_document

    stored = {"session_id": "s1", "coaching_context": _saved()}
    before = copy.deepcopy(stored)
    assert_readable(public_session_document(stored))
    assert stored == before


def test_no_message_or_button_is_written_in_staff_words():
    """The source itself, so a new branch cannot bring a note back."""
    source = BACKEND / "services" / "focus_bridge.py"
    for node in ast.walk(ast.parse(source.read_text(encoding="utf-8"))):
        if not isinstance(node, ast.Dict):
            continue
        for key, value in zip(node.keys, node.values):
            if getattr(key, "value", None) not in ("message", "label"):
                continue
            for part in ast.walk(value):
                text = getattr(part, "value", None)
                if isinstance(text, str) and " " in text:
                    assert not STAFF_WORDS.search(text), (part.lineno, text)
