"""The end screen may not say the student played an opening it cannot place.

A tester playing White was told "Learn the Nimzowitsch Defense - you played
it" after the coach answered 1.e4 with 1...Nc6 (report_2026-12-14, item a).
detect_opening_from_moves reads a list of SANs and does not know whose moves
they are, so nothing in the chain could have stopped the claim.

Whose opening it is is not recoverable from what is stored, which is the
reason the sentence now attributes it to nobody rather than guessing. The
second test below holds that reason on file, so the obvious rule -- read the
side off the last move of the opening's defining line -- is not quietly
reached for again: it gives the wrong answer on this database.
"""
import asyncio
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))

from services.opening_mastery import (  # noqa: E402
    OPENING_DATABASE,
    detect_opening_from_moves,
)
from services.postgame_analysis import _suggest_opening  # noqa: E402

NIMZOWITSCH = ["e4", "Nc6", "d4", "d5", "Nc3", "dxe4", "d5", "Nb8"]


class _NoProgress:
    """Just enough of the db for _suggest_opening: nothing learned yet."""

    class _Collection:
        @staticmethod
        async def find_one(*_args, **_kwargs):
            return None

    def __getattr__(self, _name):
        return self._Collection()


def _suggest(moves, user_color):
    history = [{"move": san} for san in moves]
    # asyncio.run, not get_event_loop(): another test file in the same session
    # can leave the default loop closed, and get_event_loop() then raises
    # instead of giving us one.
    return asyncio.run(
        _suggest_opening(_NoProgress(), "u1", history, user_color)
    )


def test_the_detector_still_finds_the_nimzowitsch_in_the_testers_game():
    """The bug was the sentence, not the detection. Keep the detection."""
    found = detect_opening_from_moves(NIMZOWITSCH[:10])
    assert found, "1.e4 Nc6 should still be recognised"


def test_white_is_not_told_he_played_blacks_opening():
    said = _suggest(NIMZOWITSCH, "white")
    if said is None:
        return  # the opening has no variations stored; nothing is claimed
    assert "you played it" not in said.lower(), said
    assert "Nimzowitsch" in said or "Defense" in said or "Defence" in said


def test_the_sentence_never_says_who_played_the_opening():
    """Either colour, any game: no attribution at all."""
    for color in ("white", "black"):
        for moves in (NIMZOWITSCH,
                      ["e4", "e5", "Nf3", "Nc6", "Bb5", "a6", "Ba4", "Nf6"],
                      ["d4", "Nf6", "c4", "e6", "Nc3", "Bb4"]):
            said = _suggest(moves, color)
            if said is None:
                continue
            assert not re.search(r"\byou played\b", said, re.I), (color, said)
            assert not re.search(r"\byour opponent played\b", said, re.I), (color, said)


def test_why_the_last_move_of_the_defining_line_cannot_give_the_side():
    """The rule that looks right, and the rows that break it.

    If it were sound, the side could be read straight off the line and the
    sentence could say who chose the opening. It is not: a third of the
    database has no line at all, and several lines run past the move the
    opening is named for.
    """
    with_no_line = [
        key for key, opening in OPENING_DATABASE.items()
        if not opening.first_moves
    ]
    assert len(with_no_line) > 20, (
        f"only {len(with_no_line)} entries lack a defining line; if the data "
        f"has been filled in, the side may now be readable -- check before "
        f"trusting it"
    )

    def side_by_last_move(key):
        line = OPENING_DATABASE[key].first_moves
        return "white" if line and (len(line) - 1) % 2 == 0 else "black"

    # Each of these the rule gets wrong: a White opening whose stored line
    # ends on a Black move, or the reverse.
    for key, really in (("kings_pawn_opening", "white"),
                        ("benoni_defense", "black")):
        if key in OPENING_DATABASE and OPENING_DATABASE[key].first_moves:
            assert side_by_last_move(key) != really, (
                f"{key} no longer breaks the rule -- re-check whether the "
                f"side can be read off the line after all"
            )
