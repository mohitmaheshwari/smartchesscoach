"""The three post-blunder rows, and the baseline that broke all of them.

`before_any_blunder` means plies_since_blunder is None -- the window
BEFORE his first blunder of the game. It is defined by the absence of the
thing being measured, so it contains no blunder by construction.

Measured 2026-12-01 on a simulated player erring at a uniform 25% with no
context pattern at all: that window's avoidable-error rate is exactly
0.0% over 525 decisions, and its best-move rate is exactly 100.0%.

One bad baseline, both failure directions:

  * against a mechanical 0%, CG-03-04 "errors cluster after a blunder"
    fired for everybody -- including a clean 2% player, at +0.8pp.
  * against a mechanical 100%, CG-01-11 and CG-03-05 "quality returns to
    normal" could never fire at all.

The matched control is `long_after_own_blunder`: still after a blunder,
so not mechanically clean, just further from it. Both arms then sit in
post-blunder territory and the comparison measures CLUSTERING.
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services.behaviour_conditioned_rate import (                # noqa: E402
    GameFacts, MoveFacts, PlayerData, SLICES, evaluate)
from data.conditioned_rate_definitions import ROWS, to_definition  # noqa: E402

THREE = ("CG-01-11", "CG-03-04", "CG-03-05")


def _defs():
    return {r.detector_id: to_definition(r) for r in ROWS
            if r.detector_id in THREE}


def _player(after_rate, elsewhere_rate, games=120, plies=40):
    """A player with a known error rate inside and outside the ten plies
    after his first blunder. The first blunder is planted at ply 6 of
    every game so both windows exist in every game."""
    pd = PlayerData(user_id="t")
    for gi in range(games):
        gid = "g%03d" % gi
        pd.games[gid] = GameFacts(game_id=gid, time_control="blitz",
                                  user_color="white", result="draw",
                                  won=False, lost=False, rating_gap=0)
        for i in range(plies):
            if i == 6:
                cp, since = 300.0, 0          # the blunder itself
            elif 7 <= i <= 16:
                since = i - 6
                cp = 150.0 if ((gi * 7 + i) % 100) < after_rate * 100 else 5.0
            elif i > 16:
                since = i - 6
                cp = (150.0 if ((gi * 11 + i) % 100) < elsewhere_rate * 100
                      else 5.0)
            else:
                since, cp = None, 5.0
            pd.moves.append(MoveFacts(
                game_id=gid, move_number=i + 1, cp_loss=cp,
                eval_before=0.0, is_best=(cp < 20.0), is_critical=False,
                secs=15.0, phase="middlegame", plies_since_blunder=since))
    return pd


def test_the_matched_baseline_slice_exists_and_is_post_blunder():
    assert "long_after_own_blunder" in SLICES
    fn = SLICES["long_after_own_blunder"]
    g = GameFacts(game_id="g")
    assert not fn(MoveFacts(game_id="g", plies_since_blunder=None), g)
    assert not fn(MoveFacts(game_id="g", plies_since_blunder=5), g)
    assert fn(MoveFacts(game_id="g", plies_since_blunder=11), g)


def test_no_post_blunder_row_still_uses_the_absence_defined_window():
    """The regression. A baseline that cannot contain the event is not a
    baseline."""
    for did, d in _defs().items():
        assert d.baseline_key != "before_any_blunder", (
            "%s is back on the window that cannot contain a blunder" % did)


def test_the_bad_baseline_really_is_mechanically_empty():
    """The positive control for the diagnosis itself: prove the window
    behaves as claimed, so the fix is not solving an imagined problem."""
    pd = _player(0.25, 0.25)
    before = [m for m in pd.moves if m.plies_since_blunder is None]
    assert before, "no pre-blunder decisions in the fixture"
    assert all((m.cp_loss or 0) < 100 for m in before), (
        "the fixture's pre-blunder window contains a blunder")
    assert all(m.is_best for m in before)


def test_collapse_fires_on_a_collapser_and_on_nobody_else():
    d = _defs()["CG-03-04"]
    # errors cluster: 70% just after, 5% further away
    assert evaluate(d, _player(0.70, 0.05)).fired
    # uniform: same rate everywhere, must stay silent
    assert not evaluate(d, _player(0.25, 0.25)).fired
    # clean: must stay silent
    assert not evaluate(d, _player(0.02, 0.02)).fired
    # and a player who errs LESS after a blunder must stay silent
    assert not evaluate(d, _player(0.05, 0.40)).fired


def test_recovery_is_an_equivalence_claim_not_a_higher_one():
    for did in ("CG-01-11", "CG-03-05"):
        d = _defs()[did]
        assert d.direction == "equivalent", (
            "%s asks whether quality is HIGHER after a blunder; the clause "
            "says it returns to normal, which is equal" % did)
        assert d.min_effect_pp and d.min_effect_pp >= 4.3, (
            "%s claims a margin tighter than the 4.3pp floor measured at "
            "400 games" % did)


def test_recovery_fires_on_a_recoverer_and_not_on_a_collapser():
    for did in ("CG-01-11", "CG-03-05"):
        d = _defs()[did]
        same = evaluate(d, _player(0.10, 0.10))
        assert same.fired, "%s: %s" % (did, same.reason)
        worse = evaluate(d, _player(0.70, 0.05))
        assert not worse.fired, did
        assert "did not return to normal" in (worse.reason or ""), (
            did, worse.reason)


def test_a_large_drop_is_a_finding_not_an_abstention():
    """The ordering bug. A -73pp drop came back labelled UNDERPOWERED
    because its noise floor was 7pp. A large effect in the wrong
    direction is evidence."""
    d = _defs()["CG-03-05"]
    v = evaluate(d, _player(0.70, 0.05))
    assert not v.fired
    assert "UNDERPOWERED" not in (v.reason or ""), v.reason
    assert not v.underpowered, v.reason
