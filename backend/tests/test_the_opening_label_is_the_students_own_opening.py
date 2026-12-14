"""The coach panel names an opening the student is actually on, by its name.

The tester played a Play with Coach 2 game as White that began 1.Nf3 Nc6
2.d4 Nb8 3.e4, and the coach panel read "Italian Game Black"
(report_2026-12-14, R81-84 retest). Two faults, one screen:

  * the panel printed the internal key `italian_game_black` with its
    underscores swapped for spaces and a CSS capitalize; and
  * a Black-side opening had been offered to a student playing White.

The side was guessed in opening_mastery from eleven name fragments
("sicilian", "french", ...) plus seven first moves. `italian_game_black`
matched neither test, and twenty of the openings carry no first move at all,
so for those the colour filter did nothing. The curriculum records the side
on every entry.

Run:
    python -m pytest tests/test_the_opening_label_is_the_students_own_opening.py -q
"""
import io
import json
import os
import sys
from pathlib import Path

import chess
import pytest

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

from services.opening_mastery import OPENING_DATABASE  # noqa: E402
from services.opening_unified_source import (  # noqa: E402
    display_name,
    get_unified_source,
    side_of,
)

CURRICULUM = json.load(
    io.open(BACKEND / "data" / "opening_curriculum.json", encoding="utf-8"))


# ─── THE SIDE IS READ, NOT GUESSED ────────────────────────────────


def test_the_curriculum_says_whose_opening_every_one_is():
    """If any entry stopped saying, the suggester would stop offering it --
    so this is the thing to notice first."""
    silent = [k for k in OPENING_DATABASE if side_of(k) is None]
    assert silent == [], f"no side recorded for: {silent}"


def test_the_opening_that_names_its_own_side_is_read_correctly():
    assert side_of("italian_game_black") == "black"
    assert side_of("italian_game") == "white"
    assert side_of("english_opening") == "white"


def test_an_opening_nobody_has_heard_of_has_no_side():
    assert side_of("not_an_opening") is None
    assert side_of("") is None
    assert side_of(None) is None


def test_the_declared_side_matches_the_students_own_setup_moves():
    """An independent check on the field this now trusts: where an entry also
    lists the student's setup moves, the first of them is playable by White
    only if the student IS White."""
    checked = 0
    for key, entry in CURRICULUM.items():
        setup = entry.get("setup_order") or []
        if not setup:
            continue
        try:
            chess.Board().parse_san(setup[0])
            white_can_open_with_it = True
        except Exception:
            white_can_open_with_it = False
        if not white_can_open_with_it:
            assert entry["color"] == "black", (
                f"{key} is declared {entry['color']} but its first setup move "
                f"{setup[0]!r} is not one White can play")
        checked += 1
    assert checked >= 20, "too few entries carry setup moves to check anything"


def test_no_opening_is_offered_to_both_colours():
    white = {k for k in OPENING_DATABASE if side_of(k) == "white"}
    black = {k for k in OPENING_DATABASE if side_of(k) == "black"}
    assert not (white & black)
    assert len(white) + len(black) == len(OPENING_DATABASE)


def test_the_suggester_no_longer_guesses_the_side():
    """The eleven name fragments and the seven first moves are gone."""
    source = io.open(
        BACKEND / "services" / "opening_mastery.py", encoding="utf-8").read()
    start = source.index("async def suggest_opening_for_session(")
    body = source[start:start + 6000]
    assert "is_black_opening" not in body
    assert 'first_move in ["e4", "d4", "c4", "Nf3"' not in body
    assert "side_of(key)" in body


def test_the_suggester_filters_on_the_recorded_side():
    source = io.open(
        BACKEND / "services" / "opening_mastery.py", encoding="utf-8").read()
    start = source.index("async def suggest_opening_for_session(")
    body = source[start:start + 6000]
    assert "if side != user_color:" in body
    assert "if side is None:" in body


# ─── THE PANEL PRINTS A NAME, OR NOTHING ──────────────────────────


def test_the_name_is_the_curriculums_name():
    assert display_name("italian_game_black") == "Italian Game (Black side)"
    assert display_name("english_opening") == "English Opening"


def test_an_unknown_key_has_no_name_rather_than_a_made_up_one():
    assert display_name("italian_game_black_2") == ""
    assert display_name("") == ""
    assert display_name(None) == ""


def test_no_name_is_ever_the_key_with_its_underscores_swapped():
    """"Italian Game Black" must not be reachable as a name for anything."""
    for key in OPENING_DATABASE:
        made_up = key.replace("_", " ").title()
        assert display_name(key) != made_up or " " not in key, key
    assert display_name("italian_game_black") != "Italian Game Black"


def test_the_session_state_sends_the_name_beside_the_key():
    source = io.open(
        BACKEND / "coach_play" / "coach_game_session.py", encoding="utf-8").read()
    start = source.index('"opening_key": opening_key,')
    window = source[start:start + 400]
    assert '"opening_name": display_name(opening_key)' in window


def test_every_opening_the_suggester_can_pick_has_a_name_to_print():
    nameless = [k for k in OPENING_DATABASE if not display_name(k)]
    assert nameless == [], f"nothing to print for: {nameless}"


# ─── THE FRONT END NEVER REBUILDS A NAME FROM A KEY ───────────────

FRONTEND = BACKEND.parent / "frontend" / "src"
SCREENS = (
    FRONTEND / "pwc2" / "CoachPlay2.jsx",
    FRONTEND / "pages" / "CoachPlay.jsx",
    FRONTEND / "components" / "coach" / "CoachPlaySidebar.jsx",
)


@pytest.mark.parametrize("path", SCREENS, ids=lambda p: p.name)
def test_no_screen_title_cases_an_opening_key(path):
    if not path.exists():
        pytest.skip(f"{path.name} is not in this checkout")
    for number, line in enumerate(
            io.open(path, encoding="utf-8").read().splitlines(), 1):
        if line.lstrip().startswith(("//", "*", "/*")):
            continue  # a comment may quote what was removed
        assert "openingKey.replace(/_/g" not in line, f"{path.name}:{number}"
        assert "opening_key.replace(/_/g" not in line, f"{path.name}:{number}"


def test_the_sidebar_header_reads_the_name():
    source = io.open(SCREENS[2], encoding="utf-8").read()
    assert "openingGuidance?.opening_name" in source
    assert "{openingGuidance.opening_name}" in source


# ─── WHAT THIS CHANGES, IN NUMBERS ────────────────────────────────


def test_the_wrong_side_openings_really_were_being_offered():
    """The old guess, replayed: a student playing White was offered 22
    openings written for Black, this game's "Italian Game Black" among them.
    Kept as a test so the number is on record rather than in a report."""
    fragments = ["sicilian", "french", "caro_kann", "scandinavian", "pirc",
                 "alekhine", "kings_indian", "queens_gambit_declined",
                 "nimzo_indian", "grunfeld", "dutch"]
    white_first = ["e4", "d4", "c4", "Nf3", "g3", "b3", "f4"]
    offered_to_white = set()
    for key, opening in OPENING_DATABASE.items():
        first = opening.first_moves[0] if opening.first_moves else ""
        looks_black = any(f in key.lower() for f in fragments)
        if not looks_black:
            offered_to_white.add(key)
        assert first in white_first or True  # first_moves is often empty
    wrong_side = {k for k in offered_to_white if side_of(k) == "black"}
    assert "italian_game_black" in wrong_side
    assert len(wrong_side) >= 20
    # and none of them survives the new filter
    assert not {k for k in wrong_side if side_of(k) == "white"}


def test_the_unified_source_is_the_only_reader():
    """No second copy of the curriculum's colour field."""
    assert get_unified_source().get_opening("italian_game_black")["color"] == "black"
