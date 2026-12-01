"""The error rate needs an opportunity denominator, like every other rate.

MEASURED 2026-12-01 on a simulated player with ONE uniform 25% error
policy everywhere -- no behavioural difference of any kind:

    balanced   14.8%
    losing     17.0%
    winning    21.8%     a 7.0pp spread, from nothing

A winning position offers bigger mistakes to make, so a fixed 100cp
threshold catches more of the same policy's errors there. Read over
decisions where a 100cp error was actually AVAILABLE, the same player
gives 24.8 / 22.1 / 24.9 -- a 2.8pp spread, around the true 25%.

On CG-01-09 the effect is exactly what it should be: the uniform player
goes from +7.5pp and FIRING to -0.1pp and silent, while a genuinely
complacent actor goes from +73.1pp to +85.4pp. The confound leaves and
the signal strengthens.

The minimum effect for a conditioned row is set from the residual
(2.8pp), not chosen: anything below it still fires on a player with no
behaviour.
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dataclasses import replace                                  # noqa: E402
from services import behaviour_conditioned_rate as bcr           # noqa: E402
from services.behaviour_conditioned_rate import (                # noqa: E402
    METRICS, RESIDUAL_CONFOUND_PP, GameFacts, MoveFacts, PlayerData)
from data.conditioned_rate_definitions import ROWS, to_definition  # noqa: E402


def _player(rate_in_slice, rate_elsewhere, available=400.0, games=150,
            plies=40):
    """Half the decisions are 'winning', with a known error rate in each.

    `available` is what the position offered; None means the analysis
    never recorded it.
    """
    pd = PlayerData(user_id="t")
    for gi in range(games):
        gid = "g%03d" % gi
        pd.games[gid] = GameFacts(game_id=gid, time_control="blitz",
                                  user_color="white", result="draw",
                                  won=False, lost=False, rating_gap=0)
        for i in range(plies):
            winning = (i % 2 == 0)
            rate = rate_in_slice if winning else rate_elsewhere
            bad = ((gi * 13 + i) % 100) < rate * 100
            pd.moves.append(MoveFacts(
                game_id=gid, move_number=i + 1,
                cp_loss=(150.0 if bad else 5.0),
                eval_before=(400.0 if winning else 0.0),
                is_best=(not bad), is_critical=False, secs=15.0,
                phase="middlegame", available_loss=available))
    return pd


def _conditioned(did):
    d = {r.detector_id: to_definition(r) for r in ROWS
         if r.detector_id == did}[did]
    return d


def test_the_conditioned_metrics_are_registered():
    assert "avoidable_error_rate_when_available" in METRICS
    assert "blunder_rate_when_available" in METRICS


def test_the_eval_slicing_rows_use_the_conditioned_metric():
    """Every row comparing one evaluation band against another is
    exposed to the confound, so none of them may use the raw rate."""
    EVAL = {"winning", "losing", "balanced", "slightly_worse",
            "clearly_worse", "clearly_better", "slightly_better"}
    for r in ROWS:
        try:
            d = to_definition(r)
        except Exception:
            continue
        if not ({d.slice_key, d.baseline_key} & EVAL):
            continue
        if d.metric_key.startswith(("avoidable_error_rate",
                                    "blunder_rate")):
            assert d.metric_key.endswith("_when_available"), (
                "%s slices on the evaluation with the raw %s, so position "
                "difficulty is mixed into its finding"
                % (d.detector_id, d.metric_key))


def test_the_minimum_effect_is_above_the_measured_residual():
    for did in ("CG-01-09", "CG-03-02"):
        d = _conditioned(did)
        assert d.min_effect_pp >= RESIDUAL_CONFOUND_PP, (
            "%s would fire inside the %0.1fpp residual confound"
            % (did, RESIDUAL_CONFOUND_PP))


def test_a_uniform_player_does_not_fire_but_a_real_one_does():
    d = _conditioned("CG-01-09")
    flat = bcr.evaluate(d, _player(0.25, 0.25))
    assert not flat.fired, (flat.delta, flat.reason)
    assert abs(flat.delta) < RESIDUAL_CONFOUND_PP, flat.delta

    clean = bcr.evaluate(d, _player(0.02, 0.02))
    assert not clean.fired, clean.delta

    real = bcr.evaluate(d, _player(0.70, 0.05))
    assert real.fired, real.reason
    assert real.delta > 50, real.delta


def test_the_raw_metric_WOULD_have_fired_on_the_uniform_player():
    """The positive control on the diagnosis. Without it, the test above
    could pass because the detector never fires at all."""
    d = replace(_conditioned("CG-01-09"),
                metric_key="avoidable_error_rate", min_effect_pp=2.0)
    # a uniform policy whose measured rate differs only because the
    # slice offers bigger mistakes: 150cp losses in the slice, 60cp
    # outside, same CHOICE frequency
    pd = PlayerData(user_id="t")
    for gi in range(150):
        gid = "g%03d" % gi
        pd.games[gid] = GameFacts(game_id=gid, time_control="blitz",
                                  user_color="white", result="draw",
                                  won=False, lost=False, rating_gap=0)
        for i in range(40):
            winning = (i % 2 == 0)
            errs = ((gi * 13 + i) % 100) < 25
            cp = (150.0 if winning else 60.0) if errs else 5.0
            pd.moves.append(MoveFacts(
                game_id=gid, move_number=i + 1, cp_loss=cp,
                eval_before=(400.0 if winning else 0.0),
                is_best=(not errs), is_critical=False, secs=15.0,
                phase="middlegame",
                available_loss=(400.0 if winning else 90.0)))
    raw = bcr.evaluate(d, pd)
    assert raw.fired, (
        "the fixture does not reproduce the confound, so the test below "
        "proves nothing")
    cond = bcr.evaluate(_conditioned("CG-01-09"), pd)
    assert not cond.fired, (
        "conditioning did not remove the confound: delta %s" % cond.delta)


def test_missing_availability_SKIPS_and_says_so_specifically():
    """"Sample too small" hid a definition contradiction for weeks. An
    absent denominator must not borrow that sentence."""
    d = _conditioned("CG-01-09")
    v = bcr.evaluate(d, _player(0.70, 0.05, available=None))
    assert not v.fired
    assert "AVAILABILITY NOT RECORDED" in (v.reason or ""), v.reason
    assert "sample too small" not in (v.reason or "").lower()
