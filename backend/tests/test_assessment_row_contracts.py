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


# ================================================================
# Grouped by shared capability, not nineteen separate projects
# ================================================================
from data.assessment_row_contracts import Capability          # noqa: E402

CONSTRUCT_FAMILIES = {
    "CG-15": Capability.LINE_SUBMISSION,
    "CG-16": Capability.EXPLICIT_EVALUATION,
    "CG-17": Capability.DECLARED_OBJECTIVE,
}


def test_every_contract_declares_a_shared_capability():
    """A twentieth row must not arrive with a surface of its own."""
    known = {v for k, v in vars(Capability).items() if not k.startswith("_")}
    for c in CONTRACTS:
        assert c.capability, "%s declares no capability" % c.detector_id
        assert c.capability in known, (c.detector_id, c.capability)


def test_all_thirty_seven_assessment_bound_rows_have_a_contract():
    """The count the ruling corrected me on: 17 of 37 was not done."""
    from data.detector_requirements import REQUIREMENTS
    bound = [r.detector_id for r in REQUIREMENTS
             if r.blocker.startswith("AS:")]
    assert len(bound) == 37
    missing = [d for d in bound if d not in BY_ID]
    assert missing == [], missing


#: Construct rows whose capability is NOT their family's default, each
#: for a stated reason. Naming them keeps the design visible instead of
#: letting the family mapping quietly become untrue.
FAMILY_EXCEPTIONS = {
    # He reconstructs a position and states a fact about it. No line is
    # submitted and no verdict is given.
    "CG-15-12": Capability.BOARD_FACT,
    # A calculation row whose QUESTION is a verdict: "evaluate the
    # position you reached". The answer is an evaluation, so it is
    # served by the evaluation capability.
    "CG-15-17": Capability.EXPLICIT_EVALUATION,
}


def test_the_construct_families_share_one_capability_each():
    """Twelve calculation rows are built once, not twelve times."""
    import collections
    seen = collections.defaultdict(set)
    for c in CONTRACTS:
        prefix = c.detector_id[:5]
        if prefix not in CONSTRUCT_FAMILIES:
            continue
        if c.detector_id in FAMILY_EXCEPTIONS:
            assert c.capability == FAMILY_EXCEPTIONS[c.detector_id], (
                c.detector_id, c.capability)
            continue
        seen[prefix].add(c.capability)
    for prefix, expected in CONSTRUCT_FAMILIES.items():
        assert seen[prefix] == {expected}, (prefix, seen[prefix])


def test_every_construct_row_uses_one_of_the_construct_capabilities():
    construct = {Capability.LINE_SUBMISSION, Capability.EXPLICIT_EVALUATION,
                 Capability.DECLARED_OBJECTIVE, Capability.BOARD_FACT}
    for c in CONTRACTS:
        if c.detector_id[:5] in CONSTRUCT_FAMILIES:
            assert c.capability in construct, (c.detector_id, c.capability)


def test_the_process_family_shares_attempt_telemetry():
    for did in PROCESS_ROW_IDS:
        if did.startswith("CG-23-"):
            assert BY_ID[did].capability == Capability.ATTEMPT_TELEMETRY, did


def test_visualization_is_its_own_capability_not_a_line_submission():
    """He submits no line and gives no verdict: he states a board fact."""
    c = BY_ID["CG-15-12"]
    assert c.capability == Capability.BOARD_FACT
    assert c.capability != Capability.LINE_SUBMISSION
    assert c.capability != Capability.EXPLICIT_EVALUATION


# ---------------------------------- the exclusions the canon repeats
def test_no_construct_row_lets_a_played_move_prove_a_mental_process():
    """The pack forbids inferring calculation or evaluation from a PGN.

    Checked on the rows whose own MUST NOT FIRE says so, rather than on
    all of them -- a row that never mentions it is not weaker for it.
    """
    for did in ("CG-15-04", "CG-15-11", "CG-16-08", "CG-16-11", "CG-17-06"):
        c = BY_ID[did]
        blob = " ".join(c.exclusions).lower()
        assert ("pgn" in blob or "move he played" in blob
                or "played move" in blob), did


def test_rows_that_forbid_a_centipawn_demand_say_so():
    for did in ("CG-15-17", "CG-16-08", "CG-16-09"):
        blob = " ".join(BY_ID[did].exclusions).lower()
        assert "centipawn" in blob, did


def test_forced_moves_are_never_evidence_where_the_canon_says_so():
    for did in ("CG-15-01", "CG-15-05", "CG-15-09", "CG-15-15"):
        blob = (" ".join(BY_ID[did].exclusions)
                + BY_ID[did].eligibility).lower()
        assert "forced" in blob, did


def test_equivalent_alternatives_are_not_marked_wrong():
    """Penalising a different-but-equal answer measures agreement with us."""
    for did in ("CG-15-04", "CG-15-10", "CG-15-15", "CG-15-16", "CG-17-01"):
        blob = (" ".join(BY_ID[did].exclusions)
                + BY_ID[did].aggregation).lower()
        assert ("equivalent" in blob or "equally good" in blob
                or "any viable" in blob), did


def test_rows_that_must_report_separately_say_so_in_the_denominator():
    """Pooling an exercise with a game proxy would hide the difference."""
    for did in ("CG-15-09", "CG-16-09", "CG-16-10", "CG-17-06"):
        c = BY_ID[did]
        blob = (c.denominator + c.aggregation).lower()
        assert "separate" in blob, did


def test_every_new_construct_row_keeps_its_unit_a_proposal():
    """Only CG-15-12 was ruled on. The other nineteen are my derivation."""
    for c in CONTRACTS:
        if c.capability in (Capability.LINE_SUBMISSION,
                            Capability.EXPLICIT_EVALUATION,
                            Capability.DECLARED_OBJECTIVE):
            assert c.unit_status == "proposed", c.detector_id
            assert "no number may be shown" in c.permitted_claim
