"""Forcedness must come from the board, not the cct_* flags.

BACKGROUND, measured 2026-11-30. analysis_worker.py joins the cct tags onto
move_evaluations with `tagged_by_ply.get(i)`, where i indexes
move_evaluations, while cct_detector.tag_moves_with_cct numbers `ply` as the
FULL-GAME ply. The join is therefore correct only when move_evaluations
holds one entry per ply with opponent moves included -- and 14 of 24,188
analysis documents (0.1%) do. For the rest, the tag for ply i lands on the
user's i-th move, a different move.

Measured against the board on 1,238 moves: cct_is_capture wrong 36.6%,
cct_is_check wrong 14.8%, cct_forcing wrong 46.5%. The user-facing register
verdict agreed with the board on 35.6% of moves, and of 464 moves that
printed "Played in the wrong register" the board supported 99 -- 78.7% of
that line was wrong, and wrong in the direction of criticising correct play.

These tests pin the board behaviour and, in particular, assert that a
WRONG stored flag can no longer change the verdict. That is the property
the bug violated.
"""

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services.move_observation_deriver import (          # noqa: E402
    SCHEMA_VERSION, _classify_register, _forcing_facts, _forcing_facts_of)

# A quiet Italian position. e1g1 castles (neither capture nor check);
# c4f7 is a capture; f3e5 is a capture. Several forcing options exist.
QUIET = "r1bqkb1r/pppp1ppp/2n2n2/4p3/2B1P3/5N2/PPPP1PPP/RNBQK2R w KQkq - 5 4"
# Back rank: a1a8 is mate, so a check is available and is the best move.
MATE = "6k1/5ppp/8/8/8/8/5PPP/R5K1 w - - 0 30"


def test_a_quiet_move_is_not_forcing_and_a_capture_is():
    f = _forcing_facts(QUIET, "e1g1", "e1g1")
    assert f is not None
    assert f["played_capture"] is False
    assert f["played_check"] is False
    assert f["played_forcing"] is False
    # captures exist in this position, so there WAS a forcing option
    assert f["had_forcing_options"] is True

    g = _forcing_facts(QUIET, "c4f7", "e1g1")
    assert g["played_capture"] is True
    assert g["played_forcing"] is True


def test_a_check_is_forcing_even_without_a_capture():
    f = _forcing_facts(MATE, "a1a8", "a1a8")
    assert f["played_capture"] is False
    assert f["played_check"] is True
    assert f["played_forcing"] is True
    assert f["best_forcing"] is True


def test_the_register_verdict_ignores_a_wrong_stored_flag():
    """THE REGRESSION. The old classifier read cct_forcing directly, so a
    misjoined flag flipped the verdict. Hand it flags that are all wrong
    and the verdict must still follow the board."""
    mv = {
        "fen_before": QUIET,
        "move_uci": "e1g1",          # quiet
        "best_move_uci": "e1g1",     # best is the same quiet move
        # every flag below is wrong on purpose
        "cct_forcing": True,
        "cct_is_check": True,
        "cct_is_capture": True,
        "cct_best_was_forcing": True,
        "cct_had_forcing_options": False,
    }
    assert _classify_register(mv) == "quiet_when_best_was_quiet"

    # and the mirror: played forcing, best was forcing
    mv2 = dict(mv, move_uci="c4f7", best_move_uci="c4f7",
               cct_forcing=False, cct_best_was_forcing=False)
    assert _classify_register(mv2) == "forcing_when_best_was_forcing"

    # a genuine mismatch still reports one
    mv3 = dict(mv, move_uci="e1g1", best_move_uci="c4f7")
    assert _classify_register(mv3) == "wrong_register"


def test_no_verdict_rather_than_a_flag_fallback():
    """When the board cannot be read the answer is None. Falling back to
    the cct_* flags would mean preferring a verdict known to be wrong on
    64.4% of moves to no verdict at all."""
    for bad in ({"fen_before": None, "move_uci": "e2e4"},
                {"fen_before": "not a fen", "move_uci": "e2e4"},
                {"fen_before": QUIET, "move_uci": None},
                {"fen_before": QUIET, "move_uci": "a1a8"}):   # illegal here
        mv = dict(bad, cct_forcing=True, cct_best_was_forcing=False,
                  cct_had_forcing_options=True)
        assert _forcing_facts_of(mv) is None
        assert _classify_register(mv) is None


def test_a_missing_best_move_gives_no_register_verdict():
    """The verdict compares the played move with the best move. Without a
    legal best move there is nothing to compare, and the old code would
    have answered anyway from cct_best_was_forcing."""
    mv = {"fen_before": QUIET, "move_uci": "e1g1", "best_move_uci": None,
          "cct_best_was_forcing": True, "cct_forcing": True,
          "cct_had_forcing_options": True}
    f = _forcing_facts_of(mv)
    assert f is not None and f["best_forcing"] is None
    assert _classify_register(mv) is None


def test_en_passant_counts_as_a_capture():
    """The reason to ask the board rather than test SAN for an 'x': this is
    a capture whose notation a naive check can still get right, but whose
    board answer is never in doubt."""
    fen = "rnbqkbnr/ppp1p1pp/8/3pPp2/8/8/PPPP1PPP/RNBQKBNR w KQkq f6 0 4"
    f = _forcing_facts(fen, "e5f6", "e5f6")
    assert f is not None
    assert f["played_capture"] is True
    assert f["played_forcing"] is True


def test_had_forcing_options_is_false_when_nothing_forces():
    """A position with no capture and no check available. If this ever
    returns True the register gate opens on every move."""
    fen = "8/8/4k3/8/8/4K3/8/8 w - - 0 50"
    f = _forcing_facts(fen, "e3e4", "e3e4")
    assert f is not None
    assert f["had_forcing_options"] is False
    # and with no decision to make, there is no register verdict
    assert _classify_register({"fen_before": fen, "move_uci": "e3e4",
                               "best_move_uci": "e3e4"}) is None


def test_schema_was_bumped_so_stored_rows_are_re_derived():
    """Every observation stored before this fix carries the flag-derived
    values. Without a bump they would be read as current."""
    assert SCHEMA_VERSION >= 26


@pytest.mark.parametrize("uci,capture,check", [
    # Bxf7+ is a capture AND a check -- f7 sits beside the king on e8. I
    # first wrote check=False here and the board corrected me, which is the
    # fifth hand-made fixture in this workstream that was wrong while the
    # code was right. It is the argument for controls built on real data.
    ("c4f7", True, True),
    ("f3e5", True, False),
    ("e1g1", False, False),
])
def test_each_move_type_reads_correctly(uci, capture, check):
    f = _forcing_facts(QUIET, uci, "e1g1")
    assert f["played_capture"] is capture
    assert f["played_check"] is check
