"""A verdict only becomes a graded answer if it had the power to be one.

Mohit's standing rule is that a null needs its power. These tests hold
the two places the harness was breaking it, both found on the sweep of
2026-12-01:

  A NULL was called powered against an INVENTED 15.0pp bar rather than
  the row's own margin. CG-01-11 measured a uniform recoverer at +1.05pp
  with a minimum detectable effect of 6.49pp, against a margin of 5.0pp.
  It genuinely could not see what the row claims -- and 6.49 < 15.0, so
  it was graded NO_FIRE. Two working detectors were a sweep away from
  being recorded as broken.

  A FIRE below the noise floor was graded as a clean FIRE, even though
  the engine says so in its own words: "fired, but the effect is below
  the 2.68pp this comparison can resolve". That made CG-04-06 fire on a
  simulated player with NO warm-up effect at all. A positive needs its
  power the same way a null does.

Neither was a detector being wrong. Both were the harness grading an
answer the sample could not support.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services.detector_test_harness import (                   # noqa: E402
    _margin_for, null_without_power, state_of)
from services.detector_test_vocabulary import EvalState        # noqa: E402


def _bus(did, **payload):
    return {"fired": {did: payload}, "errors": {}, "skipped": {}}


# ---------------------------------------------------------------------------
# the margin comes from the row, and nothing here invents one
# ---------------------------------------------------------------------------

def test_an_explicit_margin_is_read_from_the_row():
    assert _margin_for("CG-01-11") == 5.0
    assert _margin_for("CG-03-05") == 5.0
    assert _margin_for("CG-01-09") == 4.0


def test_a_row_that_leaves_the_margin_unset_inherits_the_engine_default():
    """121 of the 125 rows leave it unset. Treating that as "no margin"
    would skip the power check for almost all of them."""
    assert _margin_for("CG-04-06") == 2.0
    assert _margin_for("CG-01-01") == 2.0


def test_an_unknown_id_has_no_margin():
    assert _margin_for("CG-99-99") is None


# ---------------------------------------------------------------------------
# a null
# ---------------------------------------------------------------------------

def test_a_null_that_could_not_see_its_own_margin_abstains():
    """THE CG-01-11 CASE, with its measured numbers. mde 6.49 against a
    5.0pp margin: it has not said no, it has said nothing."""
    st, delta, why = state_of("CG-01-11", _bus(
        "CG-01-11", fired=False, _null=True, delta=1.05, mde_pp=6.49))
    assert st is EvalState.ABSTAIN
    assert delta == 1.05
    assert "no power" in why


def test_the_same_null_under_the_old_invented_bar_would_have_said_no():
    """REGRESSION. 6.49 is below the 15.0pp this used to compare against,
    so the old code graded it NO_FIRE. If this ever returns NO_FIRE
    again, the invented bar is back."""
    st, _, _ = state_of("CG-01-11", _bus(
        "CG-01-11", fired=False, _null=True, delta=1.05, mde_pp=6.49))
    assert st is not EvalState.NO_FIRE


def test_a_null_powered_past_its_margin_is_a_real_no():
    st, _, why = state_of("CG-01-11", _bus(
        "CG-01-11", fired=False, _null=True, delta=0.2, mde_pp=4.42))
    assert st is EvalState.NO_FIRE
    assert "powered to 4.4pp" in why


def test_a_null_with_no_mde_at_all_abstains():
    st, _, _ = state_of("CG-01-01", _bus(
        "CG-01-01", fired=False, _null=True, delta=None, mde_pp=None))
    assert st is EvalState.ABSTAIN


# ---------------------------------------------------------------------------
# a fire
# ---------------------------------------------------------------------------

def test_a_fire_below_the_noise_floor_abstains():
    """THE CG-04-06 CASE. +2.18pp with an mde of 2.68pp: the engine
    itself says the effect is below what the comparison can resolve, so
    grading it FIRE turned a clean player into a false positive."""
    st, delta, why = state_of("CG-04-06", _bus(
        "CG-04-06", fired=True, delta=2.18, mde_pp=2.68, underpowered=True))
    assert st is EvalState.ABSTAIN
    assert delta == 2.18
    assert "below" in why


def test_a_fire_with_power_behind_it_is_a_real_yes():
    st, delta, why = state_of("CG-04-06", _bus(
        "CG-04-06", fired=True, delta=9.4, mde_pp=1.84, underpowered=False))
    assert st is EvalState.FIRE
    assert delta == 9.4
    assert why == ""


def test_a_fire_that_does_not_report_its_power_is_still_a_yes():
    """Not every detector on the bus is a conditioned-rate row, and a
    board-read detector has no mde to report. Absence of the field must
    not be read as absence of power."""
    st, _, _ = state_of("CG-12-02", _bus("CG-12-02", fired=True,
                                         event="accepted"))
    assert st is EvalState.FIRE


# ---------------------------------------------------------------------------
# a null on an effect the sample DID resolve
# ---------------------------------------------------------------------------

def test_a_null_on_a_resolved_effect_is_a_real_no():
    """THE CG-04-06 INVERTED-ACTOR CASE, with its measured numbers.

    The actor fired at +69.12pp. The inverted actor measured -45.86pp
    with an mde of 7.28pp: the sample resolves that effect six times
    over, and the detector declined to fire on the wrong sign, which is
    the right answer. Asking instead "could it have seen 2pp" called a
    correct answer no answer at all.
    """
    st, delta, why = state_of("CG-04-06", _bus(
        "CG-04-06", fired=False, _null=True, delta=-45.86, mde_pp=7.28))
    assert st is EvalState.NO_FIRE
    assert delta == -45.86
    assert "resolves at 7.3pp" in why


def test_a_small_delta_under_a_large_mde_still_abstains():
    """The distinction has to cut both ways, or it is just a way of
    grading everything. CG-01-01's weak arm: -3.43pp with an mde of
    4.15pp against a 2.0 margin. Neither the margin nor the delta is
    resolved, so there is nothing to read."""
    st, _, why = state_of("CG-01-01", _bus(
        "CG-01-01", fired=False, _null=True, delta=-3.43, mde_pp=4.15))
    assert st is EvalState.ABSTAIN
    assert null_without_power(why)


def test_the_unpowered_reason_is_recognised_by_its_own_module():
    assert null_without_power("measured null with no power: mde=9 ...")
    assert not null_without_power("measured null, powered to 1.8pp")
    assert not null_without_power(
        "measured null on a -45.9pp effect this sample resolves at 7.3pp")
    assert not null_without_power("")
