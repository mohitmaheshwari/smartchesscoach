"""The coach pages must name ONE objective, and must say when they have none.

Two defects, both measured against production on 2026-12-09, both fixed at the
single place every coach page reads.

**Two objectives.** /learn rendered the player file's own `habit` under the
heading "the habit you're training", while Home resolved the objective through
`services.coaching_objective`, which prefers an active focus over the game
read. Over the 36 students on the current schema the two named DIFFERENT
objectives for **34** of them -- 10 of those the king_attack/king_safety pair.
The same student was told two different things to work on depending which page
he opened.

**An empty page wearing a fresh version number.** 63 of 146 accounts have no
analysed game at all. `build_and_store` has no minimum, so each of them gets a
complete, current, entirely empty file, and all five coach pages rendered that
as empty sections rather than as a coach waiting for a game.
"""
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

from services import player_coach_file as pcf  # noqa: E402


def _doc(**over):
    doc = {
        "user_id": "u1",
        "schema_version": pcf.SCHEMA_VERSION,
        "band": "1000-1399",
        "source": {"games": 40, "analysed_games_read": 30,
                   "observations_read": 120},
        "habit": {"kind": "piece_safety", "label": "Keeping your pieces safe",
                  "rule": "ask whether it can be taken", "moments": []},
    }
    doc.update(over)
    return doc


# --------------------------------------------------------------------------
# no_games: said once, by the server
# --------------------------------------------------------------------------

def test_a_file_built_from_nothing_says_so():
    out = pcf.payload(_doc(source={"games": 3, "analysed_games_read": 0}), [])
    assert out["state"] == "ready", (
        "the file IS built -- a new state value would blank every page that "
        "waits for 'ready'")
    assert out["no_games"] is True


def test_a_file_with_games_read_does_not_say_so():
    out = pcf.payload(_doc(), [])
    assert out["no_games"] is False


@pytest.mark.parametrize("source", [None, {}, {"games": 0},
                                    {"analysed_games_read": None}])
def test_a_missing_or_odd_source_block_counts_as_nothing_read(source):
    """Fails towards the honest empty state, never towards an empty page."""
    out = pcf.payload(_doc(source=source), [])
    assert out["no_games"] is True


def test_no_games_is_a_real_boolean_the_page_can_branch_on():
    """`not {}` is True but not False's type; the page does `file.no_games`."""
    for src, expect in (({"analysed_games_read": 30}, False),
                        ({"analysed_games_read": 0}, True)):
        assert pcf.payload(_doc(source=src), [])["no_games"] is expect


def test_a_building_file_has_no_opinion_yet():
    out = pcf.payload(None, [])
    assert out == {"enabled": True, "state": "building"}, (
        "the building answer must stay exactly as it was: the frontend polls "
        "on this shape")


# --------------------------------------------------------------------------
# one objective, served beside the habit
# --------------------------------------------------------------------------

def test_the_habit_is_still_served_because_it_carries_the_examples():
    out = pcf.payload(_doc(), [])
    assert out["habit"]["kind"] == "piece_safety"


def test_the_route_serves_the_resolved_objective_beside_the_file():
    """Read off the source: coach_file_for is the one chokepoint, shared by
    the player's own pages and the academy view of a student."""
    source = (BACKEND / "routes" / "home.py").read_text(encoding="utf-8")
    start = source.index("async def coach_file_for(")
    body = source[start:source.index("\n@router", start)]
    # The shared reader is the week's lead since 9C phase 2 (item 10).
    assert "lead_objective" in body, (
        "coach_file_for must resolve the objective through the shared reader, "
        "or /learn and Home can name different objectives again")
    assert 'out["objective"]' in body
    # The academy view reads the same function, so a coach and his student
    # cannot be shown two different objectives either.
    assert "from routes.home import coach_file_for" in (
        BACKEND / "routes" / "academy.py").read_text(encoding="utf-8")


def test_the_objective_failing_does_not_take_the_page_down():
    source = (BACKEND / "routes" / "home.py").read_text(encoding="utf-8")
    start = source.index("async def coach_file_for(")
    body = source[start:source.index("\n@router", start)]
    # The page reads the week's lead since 9C phase 2 (item 10).
    after = body[body.index("lead_objective"):]
    assert "except Exception" in after, (
        "a coach page must render the rest of itself when the objective "
        "cannot be read")
    assert 'out["objective"] = None' in after


# --------------------------------------------------------------------------
# one name, examples of the right thing, and who may open Learn
# --------------------------------------------------------------------------

from services import coaching_objective as co  # noqa: E402
from services import focus_bridge as fb  # noqa: E402
from services import player_coach_habit as pch  # noqa: E402


@pytest.mark.parametrize("qid,topic,expected", [
    ("gap:piece_safety:destination_safety_exact", "piece_safety", True),
    ("gap:king_safety:ignored_king_attack", "king_safety", True),
    ("gap:missed_tactic:missed_fork", "missed_tactic", True),
    ("gap:king_safety:ignored_king_attack", "piece_safety", False),
    ("gap:piece_safety:destination_safety_exact", "time_management", False),
])
def test_examples_are_matched_by_the_detector_not_by_the_habits_own_word(qid, topic, expected):
    """`kind` is "landing" where the topic is "piece_safety"."""
    assert co.habit_is_about({"quality_id": qid, "kind": "landing"}, topic) is expected


def test_every_objective_carries_the_name_both_pages_show():
    focus = {"topic_key": "piece_safety", "instruction_text": "Ask first."}
    assert co.resolve_objective(focus, None)["title"] == "Keeping your pieces safe"
    clock = {"topic_key": "time_management"}
    habit = {"habit": {"rule": "Look for their check.", "practice_key": "king_safety",
                       "label": "Not answering an attack on the king"}}
    # A focus nothing can practise gives way to the habit; the name follows.
    out = co.resolve_objective(clock, habit)
    assert (out["topic_key"], out["title"]) == ("king_safety", "Answering threats to your king")
    assert co.resolve_objective(clock, None)["title"] == "Giving the hard moves more time"


def test_home_does_not_say_undecided_when_learn_names_something():
    said = fb._no_focus_context("home", "enabled", analysed_games=40, objective={
        "topic_key": "king_safety", "title": "Answering threats to your king",
        "what_to_do": "Look for their check."})
    assert said["state"] == "no_focus" and said["primary_focus"] is None
    assert said["evidence"]["message"] == "Answering threats to your king. Look for their check."
    assert said["next_action"]["href"] == "/training/pattern/king_safety"
    assert "not settled" in fb._no_focus_context(
        "home", "enabled", analysed_games=40)["evidence"]["message"]


def _ranked(*qids):
    return [{"quality_id": q} for q in qids]


def test_the_trained_habit_is_the_objective_when_his_games_show_it():
    landing, king = "gap:piece_safety:destination_safety_exact", "gap:king_safety:ignored_king_attack"
    fork, pin = "gap:missed_tactic:missed_fork", "gap:missed_tactic:missed_pin"
    ranked = _ranked(king, fork, landing, pin)
    pick = lambda focus: [r["quality_id"] for r in pch._about_focus(ranked, focus)]  # noqa: E731
    assert pick({"topic_key": "piece_safety"}) == [landing]
    assert pick({"topic_key": "missed_tactic", "detector_quality_id": pin}) == [pin, fork]
    # Nothing in his games about it, or no focus: the games decide.
    assert pick({"topic_key": "time_management"}) == [] == pick(None)


class _Req:
    state = None


@pytest.mark.parametrize("learn,coach,open_", [
    ("", "", False), ("*", "", True), ("", "*", True), ("u1", "", True), ("u2", "", False)])
def test_who_may_open_learn(monkeypatch, learn, coach, open_):
    monkeypatch.setenv("LEARN_PAGE_USERS", learn)
    monkeypatch.setenv("BETWEEN_GAMES_USERS", coach)
    assert pcf.learn_open_for_request(_Req(), "u1") is open_
    # Opening Learn alone never swaps Home.
    assert pcf.is_enabled_for("u1") is (coach == "*")


def test_both_flags_reach_the_container():
    compose = (BACKEND.parent / "docker-compose.yml").read_text(encoding="utf-8")
    assert "LEARN_PAGE_USERS=${LEARN_PAGE_USERS:-}" in compose
    # backend and worker: the worker rebuilds the file after every game
    assert compose.count("BETWEEN_GAMES_USERS=${BETWEEN_GAMES_USERS:-}") == 2
