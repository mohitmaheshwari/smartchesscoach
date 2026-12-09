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
    assert "active_objective" in body, (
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
    after = body[body.index("active_objective"):]
    assert "except Exception" in after, (
        "a coach page must render the rest of itself when the objective "
        "cannot be read")
    assert 'out["objective"] = None' in after
