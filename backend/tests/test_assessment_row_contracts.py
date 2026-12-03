"""Every assessment row must carry its own contract, not borrow the engine's.

A shared interface is infrastructure. These tests check the thing the
2026-12-03 review said the interface does not prove: that each canonical
id has its own eligible unit, eligibility predicate, observable,
positive and negative outcome, denominator, exclusions, abstention
conditions, aggregation rule and permitted player-facing claim.
"""
from __future__ import annotations

import os
import re
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from data.assessment_row_contracts import (                    # noqa: E402
    ALL_DIMENSIONS, CONTRACTS, LONGITUDINAL_ROW_IDS, MODE_SUPPORTS,
    PROCESS_ROW_IDS, BY_ID, Dimension, EvidenceMode, contract_for,
    mode_supports, unconfirmed_units,
)

REQUIRED_TEXT = ("eligible_unit", "eligibility", "observable", "positive",
                 "negative", "denominator", "aggregation",
                 "permitted_claim")


def test_the_nineteen_rows_the_review_named_all_have_a_contract():
    want = {"CG-23-%02d" % n for n in range(3, 21)} | {"CG-22-11"}
    assert want <= set(BY_ID), sorted(want - set(BY_ID))
    assert len(want) == 19


@pytest.mark.parametrize("contract", CONTRACTS, ids=lambda c: c.detector_id)
def test_every_contract_states_all_eight_required_parts(contract):
    for field_name in REQUIRED_TEXT:
        value = getattr(contract, field_name)
        assert isinstance(value, str) and len(value) > 15, (
            "%s.%s is missing or too short to be a contract"
            % (contract.detector_id, field_name))
    assert contract.exclusions, "%s states no exclusions" % contract.detector_id
    assert contract.abstain_when, (
        "%s states no abstention conditions, so it can never stay silent "
        "for a stated cause" % contract.detector_id)
    assert contract.dimension in ALL_DIMENSIONS
    assert contract.min_observations >= 1


@pytest.mark.parametrize("contract", CONTRACTS, ids=lambda c: c.detector_id)
def test_no_contract_claims_a_number_while_its_unit_is_unconfirmed(contract):
    """Provenance honesty: no unit was supplied, so none may show a number."""
    if contract.unit_status == "confirmed":
        return
    assert "no number may be shown" in contract.permitted_claim, (
        "%s has a proposed unit but its permitted_claim does not forbid "
        "showing a number" % contract.detector_id)


#: The only units that were actually ruled on, rather than proposed by
#: me. CG-15-12's eligible unit is stated in full in the 2026-12-03
#: ruling. Everything else is still my derivation from the canonical
#: FIRE wording and must stay flagged as such.
CONFIRMED_UNITS = {"CG-15-12"}


def test_only_the_units_that_were_actually_ruled_on_are_confirmed():
    """A unit marked confirmed must be one somebody really decided.

    The first review said to use the eligible-unit decisions "supplied
    in this review" and supplied none, so this guards against a
    proposal quietly becoming a decision. Adding to CONFIRMED_UNITS has
    to be a deliberate edit with a ruling behind it.
    """
    confirmed = set(BY_ID) - set(unconfirmed_units())
    assert confirmed == CONFIRMED_UNITS, (
        "confirmed units changed; check each one was actually ruled on")
    assert all(c.threshold_status == "provisional" for c in CONTRACTS), (
        "no threshold here is calibrated -- no player has answered yet")


def test_a_confirmed_unit_still_may_not_publish_a_number():
    """Its unit is settled; its thresholds are not."""
    for did in CONFIRMED_UNITS:
        c = BY_ID[did]
        assert c.unit_status == "confirmed"
        assert c.threshold_status == "provisional"
        assert "no number may be shown" in c.permitted_claim


@pytest.mark.parametrize("contract", CONTRACTS, ids=lambda c: c.detector_id)
def test_no_contract_describes_its_thresholds_as_calibrated(contract):
    """Calibration needs observations, and prod holds none from a player."""
    blob = " ".join(getattr(contract, f) for f in REQUIRED_TEXT).lower()
    assert "calibrated" not in blob or "until calibrated" in blob, (
        "%s calls something calibrated; nothing here is" % contract.detector_id)


def test_the_denominator_is_never_simply_items_offered_where_that_is_wrong():
    """An item never answered has no speed; an offer never shown is not a
    refusal. Each row says what its own denominator is, and the two
    families must not share one."""
    speed = contract_for("CG-23-03")
    assert "NOT items offered" in speed.denominator

    avoidance = contract_for("CG-23-15")
    assert "IMPRESSION" in avoidance.denominator.upper()


def test_transfer_requires_a_board_denominator_not_an_exercise_one():
    t = contract_for("CG-23-18")
    assert "IN GAMES" in t.denominator
    assert "cannot evidence transfer to itself" in t.denominator


def test_difficulty_rows_refuse_a_circular_difficulty_label():
    """Deriving difficulty from the resulting error is forbidden."""
    for did in ("CG-23-07", "CG-23-17"):
        c = contract_for(did)
        blob = " ".join(c.exclusions) + c.eligibility
        assert "circular" in blob or "inferred from" in blob, did


def test_causal_rows_refuse_a_causal_claim_without_a_comparison():
    for did in ("CG-23-12", "CG-23-20"):
        c = contract_for(did)
        assert "causal" in c.permitted_claim or "causal" in " ".join(
            c.exclusions), did


def test_cg_22_11_abstains_by_design():
    c = contract_for("CG-22-11")
    assert "always, by default" in c.abstain_when
    assert c.permitted_claim.startswith("nothing")
    assert c.route == "longitudinal"


def test_cg_23_19_is_longitudinal_and_not_an_assessment_row():
    """The one of the eighteen that the process rows do not represent."""
    c = contract_for("CG-23-19")
    assert c.route == "longitudinal"
    assert "CG-23-19" not in PROCESS_ROW_IDS
    assert "CG-23-19" in LONGITUDINAL_ROW_IDS
    assert "player-month" in c.eligible_unit


def test_the_process_rows_match_the_engine_exactly():
    """One engine, and the two lists must not drift apart."""
    from services.micro_assessment import PROCESS_ROWS
    contracted = {d for d in PROCESS_ROW_IDS if d.startswith("CG-23-")}
    assert contracted == set(PROCESS_ROWS), (
        "engine PROCESS_ROWS and the contracts disagree: %s"
        % (contracted ^ set(PROCESS_ROWS)))


def test_seventeen_process_rows_and_two_longitudinal_rows():
    assert len([d for d in PROCESS_ROW_IDS if d.startswith("CG-23-")]) == 17
    assert set(LONGITUDINAL_ROW_IDS) == {"CG-23-19", "CG-22-11"}


# --------------------------------------------------- the evidence modes
def test_a_diagnostic_replay_cannot_evidence_independence_or_transfer():
    assert not mode_supports(EvidenceMode.DIAGNOSTIC_REPLAY,
                             Dimension.INDEPENDENT_RECOGNITION)
    assert not mode_supports(EvidenceMode.DIAGNOSTIC_REPLAY,
                             Dimension.REAL_GAME_TRANSFER)
    assert mode_supports(EvidenceMode.DIAGNOSTIC_REPLAY,
                         Dimension.PROMPTED_RECOGNITION)


def test_only_transfer_mode_evidences_real_game_transfer():
    supporting = [m for m in MODE_SUPPORTS
                  if mode_supports(m, Dimension.REAL_GAME_TRANSFER)]
    assert supporting == [EvidenceMode.TRANSFER]


def test_an_unknown_mode_supports_nothing():
    for d in ALL_DIMENSIONS:
        assert not mode_supports("made_up_mode", d)
        assert not mode_supports("", d)


def test_every_dimension_is_reachable_by_some_mode():
    """A dimension no mode can evidence would be permanently unprovable."""
    reachable = {d for ms in MODE_SUPPORTS.values() for d in ms}
    assert reachable == set(ALL_DIMENSIONS), set(ALL_DIMENSIONS) - reachable
