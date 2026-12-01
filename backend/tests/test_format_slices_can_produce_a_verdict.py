"""The four format rows must be able to return a verdict at all.

FOUND 2026-12-01 by a simulated player built to err 26.1% in bullet and
about 1.3% in every other format. All four of CG-21-03 bullet, CG-21-04
blitz, CG-21-05 rapid and CG-21-06 classical came back "sample too
small" with one arm at exactly zero: slice 1441 against baseline 0 for
bullet, and slice 0 against baseline 1441 for the other three.

The cause was two instructions contradicting each other.
`same_time_control` holds the format fixed so a rate difference is not
really a format difference, and it does that by keeping only the most
common time control in BOTH arms. For a row whose slice IS a format,
that empties one arm outright, so the row could never produce a verdict
for anybody -- real player or simulated.

These tests pin both halves: the format rows work, and the rows that
genuinely need the format held fixed still have it held.
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services.behaviour_conditioned_rate import (                # noqa: E402
    GameFacts, MoveFacts, PlayerData, TIME_CONTROL_SLICES, evaluate)
from data.conditioned_rate_definitions import ROWS, to_definition  # noqa: E402

FORMAT_ROWS = ("CG-21-03", "CG-21-04", "CG-21-05", "CG-21-06")
FORMATS = ("bullet", "blitz", "rapid", "classical")


def _player(bad_format: str, bad_rate: float = 0.40,
            good_rate: float = 0.02, games_per_format: int = 40,
            moves_per_game: int = 30) -> PlayerData:
    """A player who errs in ONE format and is clean in the others."""
    pd = PlayerData(user_id="fmt")
    for fi, fmt in enumerate(FORMATS):
        for g in range(games_per_format):
            gid = "%s_%d" % (fmt, g)
            pd.games[gid] = GameFacts(
                game_id=gid, time_control=fmt, user_color="white",
                result="win", won=True, lost=False, rating_gap=0)
            rate = bad_rate if fmt == bad_format else good_rate
            n_bad = int(round(rate * moves_per_game))
            for i in range(moves_per_game):
                pd.moves.append(MoveFacts(
                    game_id=gid, move_number=i + 1,
                    cp_loss=(150.0 if i < n_bad else 5.0),
                    eval_before=0.0, is_best=(i >= n_bad),
                    is_critical=False, secs=15.0, phase="middlegame"))
    return pd


def _defs():
    return {r.detector_id: to_definition(r) for r in ROWS
            if r.detector_id in FORMAT_ROWS}


def test_neither_arm_of_a_format_row_is_empty():
    """The exact symptom: one arm at zero, so no verdict is possible."""
    pd = _player("bullet")
    for did, d in _defs().items():
        v = evaluate(d, pd)
        assert v.slice_den > 0, "%s has an EMPTY SLICE" % did
        assert v.base_den > 0, "%s has an EMPTY BASELINE" % did
        assert "sample too small" not in (v.reason or ""), (did, v.reason)


def test_the_format_the_player_is_bad_in_is_the_one_that_fires():
    for bad in FORMATS:
        pd = _player(bad)
        fired = []
        for did, d in _defs().items():
            if evaluate(d, pd).fired:
                fired.append(did)
        want = {"bullet": "CG-21-03", "blitz": "CG-21-04",
                "rapid": "CG-21-05", "classical": "CG-21-06"}[bad]
        assert fired == [want], (
            "bad in %s: expected only %s to fire, got %s"
            % (bad, want, fired))


def test_a_player_even_across_formats_sets_off_none_of_them():
    """The negative control. Without it, a row that fires on everyone
    would pass the test above."""
    pd = _player("none")          # no format matches, so all are clean
    for did, d in _defs().items():
        assert not evaluate(d, pd).fired, "%s fired on an even player" % did


def test_the_exemption_is_narrow_and_named():
    """Only the format slices are exempt. A row that conditions on
    anything else must still have the time control held fixed, or we
    would have traded one confound for another."""
    assert TIME_CONTROL_SLICES == frozenset({
        "tc_bullet", "tc_blitz", "tc_rapid", "tc_classical"})
    for r in ROWS:
        try:
            d = to_definition(r)
        except Exception:
            continue
        if not d.same_time_control:
            continue
        exempt = bool({d.slice_key, d.baseline_key} & TIME_CONTROL_SLICES)
        if exempt:
            assert d.detector_id in FORMAT_ROWS, (
                "%s is exempt from same_time_control and is not a format "
                "row -- the exemption has widened" % d.detector_id)
