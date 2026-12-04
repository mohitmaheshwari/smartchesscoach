from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from services.human_behavior_engine import MoveContext, MoveDistribution
from services.human_policy_runtime import (
    MAIA2_LOWEST_RESOLVED_ELO,
    MAIA2_PINNED_PACKAGE_VERSION,
    NO_POPULATION_CLAIM_WARNINGS,
    OTTER_PINNED_PACKAGE_VERSION,
    VALIDATED_ELO_MAX,
    VALIDATED_ELO_MIN,
    HumanPolicyError,
    HumanPolicyEvidence,
    _configured_elo_bounds,
    derive_human_policy_evidence,
    human_policy_evidence_matches_context,
    history_reaches_fen,
    population_claim_permitted,
)


FEN_AFTER_E4_E5 = "rnbqkbnr/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 2"
HISTORY = ("e2e4", "e7e5")
ENABLED = {"HUMAN_POLICY_EVIDENCE_ENABLED": "true"}


class FakeProvider:
    def __init__(self, provider: str, probabilities, *, available=True):
        self.provider = provider
        self.probabilities = probabilities
        self._available = available
        self.seen_contexts = []

    def available(self):
        return self._available

    def predict(self, ctx, top_k=20):
        self.seen_contexts.append(ctx)
        version = (
            OTTER_PINNED_PACKAGE_VERSION
            if self.provider == "otter"
            else MAIA2_PINNED_PACKAGE_VERSION
        )
        return MoveDistribution(
            self.provider,
            version,
            self.probabilities,
        )


def context(**overrides):
    value = dict(
        fen=FEN_AFTER_E4_E5,
        player_elo=1200,
        opponent_elo=1250,
        time_control="600+0",
        history_uci=HISTORY,
        move_number=2,
    )
    value.update(overrides)
    return MoveContext(**value)


def test_history_must_legally_replay_to_the_exact_position():
    assert history_reaches_fen(HISTORY, FEN_AFTER_E4_E5) is True
    assert history_reaches_fen(("e2e4",), FEN_AFTER_E4_E5) is False
    assert history_reaches_fen(("e2e5",), FEN_AFTER_E4_E5) is False


def test_verified_history_selects_otter_with_locked_neutral_clock_only():
    otter = FakeProvider("otter", {"g1f3": 0.55, "f1c4": 0.25})
    maia = FakeProvider("maia2", {"g1f3": 0.4})
    evidence, reason = derive_human_policy_evidence(
        context(clock_seconds=8, clock_fraction=0.01),
        otter=otter,
        maia=maia,
        env=ENABLED,
    )
    assert reason == "otter_history"
    assert evidence is not None
    assert evidence.provider == "otter"
    assert evidence.history_mode == "verified"
    assert evidence.provider_role == "preferred_history"
    assert evidence.rank_of("g1f3") == 1
    assert "clock_ignored_by_locked_policy" in evidence.warnings
    assert otter.seen_contexts[0].clock_seconds is None
    assert otter.seen_contexts[0].clock_fraction == 0.5
    assert evidence.contract_dict()["clock_mode"] == "controlled_neutral_0.5"
    assert evidence.contract_dict()["clock_used_for_causal_diagnosis"] is False
    assert evidence.contract_dict()["chess_authority"] is False


def test_missing_or_mismatched_history_uses_maia_fallback():
    evidence, reason = derive_human_policy_evidence(
        context(history_uci=("e2e4",)),
        otter=FakeProvider("otter", {"g1f3": 0.9}),
        maia=FakeProvider("maia2", {"g1f3": 0.4, "b1c3": 0.3}),
        env=ENABLED,
    )
    assert reason == "maia_fallback"
    assert evidence is not None
    assert evidence.provider == "maia2"
    assert evidence.history_mode == "none"
    assert "history_does_not_reach_position" in evidence.warnings


def test_unavailable_otter_falls_back_without_breaking_analysis():
    evidence, reason = derive_human_policy_evidence(
        context(),
        otter=FakeProvider("otter", {}, available=False),
        maia=FakeProvider("maia2", {"g1f3": 0.4}),
        env=ENABLED,
    )
    assert reason == "maia_fallback"
    assert evidence is not None
    assert "otter_provider_unavailable" in evidence.warnings


def test_illegal_otter_output_is_rejected_before_maia_fallback():
    evidence, reason = derive_human_policy_evidence(
        context(),
        otter=FakeProvider("otter", {"a1a8": 0.9}),
        maia=FakeProvider("maia2", {"g1f3": 0.4}),
        env=ENABLED,
    )
    assert reason == "maia_fallback"
    assert evidence is not None
    assert "otter_output_rejected" in evidence.warnings


def test_if_every_provider_is_bad_the_runtime_abstains():
    evidence, reason = derive_human_policy_evidence(
        context(),
        otter=FakeProvider("otter", {"a1a8": 0.9}),
        maia=FakeProvider("maia2", {"a1a8": 0.9}),
        env=ENABLED,
    )
    assert evidence is None
    assert reason == "maia_output_rejected"


def test_impossible_probability_mass_is_rejected_before_it_can_rank_moves():
    evidence, reason = derive_human_policy_evidence(
        context(),
        otter=FakeProvider("otter", {"g1f3": 0.8, "f1c4": 0.8}),
        maia=FakeProvider("maia2", {"g1f3": 0.9, "b1c3": 0.9}),
        env=ENABLED,
    )
    assert evidence is None
    assert reason == "maia_output_rejected"


def test_human_policy_can_rank_only_the_supplied_verified_candidate_set():
    evidence, _ = derive_human_policy_evidence(
        context(),
        otter=FakeProvider("otter", {"g1f3": 0.55, "f1c4": 0.25, "b1c3": 0.1}),
        maia=FakeProvider("maia2", {"g1f3": 0.4}),
        env=ENABLED,
    )
    assert evidence.rank_verified_candidates(("b1c3", "f1c4")) == ("f1c4", "b1c3")
    assert "g1f3" not in evidence.rank_verified_candidates(("b1c3", "f1c4"))


def test_contract_round_trip_and_stale_fingerprint_rejection():
    evidence, _ = derive_human_policy_evidence(
        context(),
        otter=FakeProvider("otter", {"g1f3": 0.55}),
        maia=FakeProvider("maia2", {"g1f3": 0.4}),
        env=ENABLED,
    )
    packet = evidence.contract_dict()
    assert HumanPolicyEvidence.from_contract(packet) == evidence
    packet["input_fingerprint"] = "0" * 64
    with pytest.raises(HumanPolicyError, match="fingerprint mismatch"):
        HumanPolicyEvidence.from_contract(packet)


def test_stored_evidence_is_bound_to_exact_history_not_only_ply_count():
    ctx = context()
    evidence, _ = derive_human_policy_evidence(
        ctx,
        otter=FakeProvider("otter", {"g1f3": 0.55}),
        maia=FakeProvider("maia2", {"g1f3": 0.4}),
        env=ENABLED,
    )
    assert human_policy_evidence_matches_context(evidence, ctx) is True
    wrong_same_length = context(history_uci=("d2d4", "d7d5"))
    assert human_policy_evidence_matches_context(evidence, wrong_same_length) is False


def test_flag_off_is_a_strict_noop():
    assert derive_human_policy_evidence(
        context(),
        otter=FakeProvider("otter", {"g1f3": 0.5}),
        maia=FakeProvider("maia2", {"g1f3": 0.4}),
        env={},
    ) == (None, "disabled")


@pytest.mark.parametrize("player_elo,opponent_elo", [(599, 1200), (1501, 1200)])
def test_runtime_abstains_outside_the_measured_rating_population(player_elo, opponent_elo):
    assert derive_human_policy_evidence(
        context(player_elo=player_elo, opponent_elo=opponent_elo),
        otter=FakeProvider("otter", {"g1f3": 0.5}),
        maia=FakeProvider("maia2", {"g1f3": 0.4}),
        env=ENABLED,
    ) == (None, "outside_validated_rating_range")


def test_observed_opponent_rating_may_be_outside_target_player_population():
    evidence, reason = derive_human_policy_evidence(
        context(opponent_elo=1800),
        otter=FakeProvider("otter", {"g1f3": 0.5}),
        maia=FakeProvider("maia2", {"g1f3": 0.4}),
        env=ENABLED,
    )
    assert reason == "otter_history"
    assert evidence.opponent_elo == 1800


def test_provider_version_drift_is_rejected_even_when_moves_are_legal():
    class Drifted(FakeProvider):
        def predict(self, ctx, top_k=20):
            return MoveDistribution(self.provider, "99.0.0", self.probabilities)

    evidence, reason = derive_human_policy_evidence(
        context(),
        otter=Drifted("otter", {"g1f3": 0.5}),
        maia=Drifted("maia2", {"g1f3": 0.4}),
        env=ENABLED,
    )
    assert evidence is None
    assert reason == "maia_output_rejected"


# ------------------------------------------------ the configurable band
#
# The 600-1500 gate arrived with the original integration (87372232) and
# no document explains it. It is now settable, the default is unchanged,
# and these tests exercise the widened path -- which nothing did before,
# because every existing test above passes on the default band alone.


def _band(minimum=None, maximum=None):
    env = dict(ENABLED)
    if minimum is not None:
        env["HUMAN_POLICY_ELO_MIN"] = str(minimum)
    if maximum is not None:
        env["HUMAN_POLICY_ELO_MAX"] = str(maximum)
    return env


def test_the_default_band_is_still_the_validated_one_with_nothing_set():
    assert _configured_elo_bounds({}) == (VALIDATED_ELO_MIN, VALIDATED_ELO_MAX)
    assert _configured_elo_bounds(ENABLED) == (600, 1500)


def test_a_widened_band_admits_a_player_the_default_refuses():
    """Parth's games sit at 1816-2047, which the default band refuses."""
    refused = derive_human_policy_evidence(
        context(player_elo=1816),
        otter=FakeProvider("otter", {"g1f3": 0.5}),
        maia=FakeProvider("maia2", {"g1f3": 0.4}),
        env=ENABLED,
    )
    assert refused == (None, "outside_validated_rating_range")

    evidence, reason = derive_human_policy_evidence(
        context(player_elo=1816),
        otter=FakeProvider("otter", {"g1f3": 0.5}),
        maia=FakeProvider("maia2", {"g1f3": 0.4}),
        env=_band(maximum=2100),
    )
    assert reason == "otter_history"
    assert evidence is not None
    assert evidence.player_elo == 1816


def test_a_row_outside_the_default_band_says_so_in_its_own_warnings():
    """The band moved, so the row must carry where it came from.

    Without this a reader cannot tell a 1816 row from a 1200 one, and
    the frozen corpus only ever measured the second.
    """
    evidence, _ = derive_human_policy_evidence(
        context(player_elo=1816),
        otter=FakeProvider("otter", {"g1f3": 0.5}),
        maia=FakeProvider("maia2", {"g1f3": 0.4}),
        env=_band(maximum=2100),
    )
    assert "outside_default_validated_range" in evidence.warnings
    # And it survives the round trip through storage, or the mark is lost
    # the moment the row is written.
    assert "outside_default_validated_range" in (
        HumanPolicyEvidence.from_contract(evidence.contract_dict()).warnings)


def test_a_row_inside_the_default_band_carries_no_such_warning():
    evidence, _ = derive_human_policy_evidence(
        context(player_elo=1200),
        otter=FakeProvider("otter", {"g1f3": 0.5}),
        maia=FakeProvider("maia2", {"g1f3": 0.4}),
        env=_band(maximum=2100),
    )
    assert "outside_default_validated_range" not in evidence.warnings


@pytest.mark.parametrize("bad", ["", "   ", "nineteen", "1800.5", "None"])
def test_a_typo_falls_back_to_the_default_band_rather_than_raising(bad):
    """A bad environment variable must not take the pipeline down, and
    must not widen the band by accident either."""
    env = dict(ENABLED)
    env["HUMAN_POLICY_ELO_MAX"] = bad
    assert _configured_elo_bounds(env) == (VALIDATED_ELO_MIN, VALIDATED_ELO_MAX)
    assert derive_human_policy_evidence(
        context(player_elo=1816),
        otter=FakeProvider("otter", {"g1f3": 0.5}),
        maia=FakeProvider("maia2", {"g1f3": 0.4}),
        env=env,
    ) == (None, "outside_validated_rating_range")


def test_inverted_bounds_fall_back_to_the_default_band():
    """A minimum above the maximum would admit nobody at all."""
    assert _configured_elo_bounds(
        _band(minimum=2000, maximum=1000)) == (600, 1500)
    # Setting only a minimum above the default maximum inverts it too.
    assert _configured_elo_bounds(_band(minimum=2000)) == (600, 1500)


def test_zero_is_treated_as_unset_not_as_a_floor_of_zero():
    """Documented quirk: the code reads a non-positive value as absent."""
    assert _configured_elo_bounds(_band(minimum=0)) == (600, 1500)
    assert _configured_elo_bounds(_band(minimum=-50)) == (600, 1500)


def test_the_band_may_also_be_narrowed_and_narrowing_is_silent():
    """Narrowing refuses rows the corpus did measure, which is safe, so
    it earns no warning -- unlike widening."""
    assert _configured_elo_bounds(_band(maximum=1000)) == (600, 1000)
    assert derive_human_policy_evidence(
        context(player_elo=1200),
        otter=FakeProvider("otter", {"g1f3": 0.5}),
        maia=FakeProvider("maia2", {"g1f3": 0.4}),
        env=_band(maximum=1000),
    ) == (None, "outside_validated_rating_range")


def test_the_band_reaches_every_process_that_writes_evidence():
    """The regression this guards: the flags existed in code with no way
    to set them in production, because neither compose file passed them
    through. The worker is what writes stored evidence, so a band set on
    the backend alone would make a row's eligibility depend on which
    process happened to produce it.
    """
    root = Path(__file__).resolve().parents[2]
    expected = {
        "docker-compose.yml": ("backend", "analysis-worker"),
        "docker-compose.prod.yml": ("app",),
    }
    for filename, services in expected.items():
        config = yaml.safe_load((root / filename).read_text(encoding="utf-8"))
        for service in services:
            env = config["services"][service]["environment"]
            for name in ("HUMAN_POLICY_ELO_MIN", "HUMAN_POLICY_ELO_MAX"):
                assert "%s=${%s:-}" % (name, name) in env, (
                    filename, service, name)
            # The default lives in Python only, so compose must not
            # restate 600 or 1500 and give us two sources of truth.
            assert "HUMAN_POLICY_ELO_MIN=${HUMAN_POLICY_ELO_MIN:-600}" not in env
            assert "HUMAN_POLICY_ELO_MAX=${HUMAN_POLICY_ELO_MAX:-1500}" not in env


# ----------------------------------- the model's own resolution floor
#
# The band marks ratings ABOVE the corpus. This marks ratings the corpus
# always included and the model cannot tell apart, which is the half
# nobody had flagged.


def _maia_row(player_elo):
    """A row from the maia fallback path, which is where the floor lives."""
    evidence, reason = derive_human_policy_evidence(
        MoveContext(
            fen=FEN_AFTER_E4_E5,
            player_elo=player_elo,
            opponent_elo=1250,
            time_control="600+0",
            history_uci=(),          # no history -> maia fallback
            move_number=2,
        ),
        otter=FakeProvider("otter", {"g1f3": 0.5}),
        maia=FakeProvider("maia2", {"g1f3": 0.4}),
        env=_band(minimum=400, maximum=2100),
    )
    assert reason == "maia_fallback", reason
    return evidence


def test_the_hardcoded_floor_still_matches_maia2s_own_bucketing():
    """The constant is hardcoded so an absent maia2 cannot break the
    pipeline at import. This is what keeps it honest: if the package
    rebuckets, this goes red instead of the constant going stale.
    """
    maia_utils = pytest.importorskip("maia2.utils")
    buckets = maia_utils.create_elo_dict()
    lowest = MAIA2_LOWEST_RESOLVED_ELO
    # Everything below the floor shares one category...
    collapsed = {maia_utils.map_to_category(elo, buckets)
                 for elo in (0, 600, 800, 1000, lowest - 1)}
    assert len(collapsed) == 1, collapsed
    # ...and the floor itself is the first rating that leaves it.
    assert (maia_utils.map_to_category(lowest, buckets)
            not in collapsed)


def test_a_sub_floor_rating_is_marked_and_a_resolved_one_is_not():
    assert "rating_below_model_resolution" in _maia_row(800).warnings
    assert "rating_below_model_resolution" in _maia_row(1099).warnings
    assert "rating_below_model_resolution" not in _maia_row(1100).warnings
    assert "rating_below_model_resolution" not in _maia_row(1200).warnings


def test_the_floor_marking_is_scoped_to_the_maia_provider():
    """The sub-1100 collapse is Maia-2's bucketing. Marking a history
    -aware otter row with it would claim something about a model we did
    not measure.
    """
    evidence, reason = derive_human_policy_evidence(
        context(player_elo=800),
        otter=FakeProvider("otter", {"g1f3": 0.5}),
        maia=FakeProvider("maia2", {"g1f3": 0.4}),
        env=_band(minimum=400),
    )
    assert reason == "otter_history"
    assert "rating_below_model_resolution" not in evidence.warnings


def test_the_floor_sits_inside_the_band_we_call_validated():
    """600-1500 was never tracking model fidelity, and this pins it:
    a rating the default band admits can still be unresolvable.
    """
    assert VALIDATED_ELO_MIN < MAIA2_LOWEST_RESOLVED_ELO <= VALIDATED_ELO_MAX
    row = _maia_row(800)
    assert "outside_default_validated_range" not in row.warnings
    assert "rating_below_model_resolution" in row.warnings


# ------------------------------------------- what may be said about people
def test_a_clean_row_may_support_a_population_claim():
    evidence, _ = derive_human_policy_evidence(
        context(player_elo=1200),
        otter=FakeProvider("otter", {"g1f3": 0.5}),
        maia=FakeProvider("maia2", {"g1f3": 0.4}),
        env=ENABLED,
    )
    assert evidence.warnings == () or population_claim_permitted(evidence)
    assert population_claim_permitted(evidence) is True


@pytest.mark.parametrize("warning", sorted(NO_POPULATION_CLAIM_WARNINGS))
def test_either_rating_caveat_withholds_a_population_claim(warning):
    evidence, _ = derive_human_policy_evidence(
        context(player_elo=1200),
        otter=FakeProvider("otter", {"g1f3": 0.5}),
        maia=FakeProvider("maia2", {"g1f3": 0.4}),
        env=ENABLED,
    )
    marked = HumanPolicyEvidence.from_contract({
        **evidence.contract_dict(),
        "warnings": list(evidence.warnings) + [warning],
    })
    assert population_claim_permitted(marked) is False


def test_an_unrelated_warning_does_not_withhold_a_population_claim():
    """Over-withholding is its own failure: a clock note says nothing
    about whether the rating was measured."""
    evidence, _ = derive_human_policy_evidence(
        context(player_elo=1200),
        otter=FakeProvider("otter", {"g1f3": 0.5}),
        maia=FakeProvider("maia2", {"g1f3": 0.4}),
        env=ENABLED,
    )
    marked = HumanPolicyEvidence.from_contract({
        **evidence.contract_dict(),
        "warnings": ["clock_ignored_by_locked_policy"],
    })
    assert population_claim_permitted(marked) is True


def test_selecting_candidates_is_never_gated_on_the_population_check():
    """A marked row still ranks a separately verified safe set. The gate
    is on asserting, not on using -- otherwise widening the band would
    quietly withhold candidates from the players it was meant to serve.
    """
    row = _maia_row(800)
    assert population_claim_permitted(row) is False
    assert row.probabilities, "the distribution is still there to rank with"
    assert row.rank_of("g1f3") == 1
