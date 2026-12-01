"""The five rows that were waived for a reason that was not true.

Each is tested against an actor built to do the thing and a clean
control built not to. The two that matter most:

  * revenge_only requeues fast after a loss and plays no worse. CG-04-03
    must fire and CG-04-04 must NOT, because the tilt clause requires
    BOTH signals and a fast requeue alone is not tilt.

  * the threshold for "unusually short" is measured on the gaps that
    follow a win or a draw. It first used the overall median, which
    contains the post-loss gaps, so a caricature who requeued fast after
    every loss had a median that WAS the fast gap and the detector saw
    nothing. The behaviour disappeared by becoming his norm.
"""

from __future__ import annotations

import io
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services.detector_bus import (                              # noqa: E402
    PlayerContext, registry, run_player_detectors)
import services.detector_catalogue                               # noqa: E402,F401
from services.detector_session_outcomes import ROWS              # noqa: E402

FIVE = [r[0] for r in ROWS]
BANK = ("C:/Users/MIISCO/AppData/Local/Temp/claude/381e10e3a841b12d/"
        "34be55a9-e863-4a4f-a3ae-54e7727f9f94/scratchpad/board/bank.json")


def test_all_five_are_registered_as_player_scope():
    reg = registry()
    assert len(ROWS) == 5
    for did, name, qid, fn in ROWS:
        assert did in reg, "%s not on the bus" % did
        assert reg[did].scope == "player"
        assert qid.startswith("behaviour:")


def test_none_of_them_claims_a_mental_state():
    """Two carry 'possible' and 'potentially' in the catalogue on
    purpose. Nothing here may assert a feeling or a condition."""
    import inspect
    from services import detector_session_outcomes as mod
    src = inspect.getsource(mod)
    for word in ("he feels", "is tilted", "is angry", "is frustrated",
                 "emotional state", "is anxious"):
        assert word not in src.lower(), "claims a mental state: %r" % word


def test_a_player_with_no_games_skips_rather_than_passing_quietly():
    from services.behaviour_conditioned_rate import PlayerData
    out = run_player_detectors(
        PlayerContext(user_id="empty", player_data=PlayerData(user_id="e")),
        only=FIVE)
    assert not out["fired"]
    assert not out["errors"], out["errors"]
    assert len(out["skipped"]) == 5, out


def _synth(label, dials, games=200, seed=13):
    from services.detector_test_harness import Actor, synthesize
    from services.detector_test_vocabulary import ControlRole
    with io.open(BANK, encoding="utf-8") as fh:
        bank = json.load(fh)
    return synthesize(bank, Actor(label, ControlRole.EXTREME_ACTOR, dials),
                      0.90, n_games=games, seed=seed)


def _fired(label, dials):
    c = _synth(label, dials)
    out = run_player_detectors(
        PlayerContext(user_id=label, player_data=c.player_data), only=FIVE)
    assert not out["errors"], out["errors"]
    return set(out["fired"])


needs_bank = pytest.mark.skipif(
    not os.path.exists(BANK),
    reason="the position bank is a local artefact; rebuild it with "
           "scripts/build_position_bank.py")


@needs_bank
def test_each_actor_sets_off_its_own_row_and_the_control_sets_off_none():
    from services.detector_test_harness import Dials
    cases = {
        "revenge_only": (Dials(base_error=0.10, severity_cp=100,
                               requeue_fast_after_loss=0.03),
                         {"CG-04-03"}),
        "abandoner": (Dials(base_error=0.30, severity_cp=100,
                            terminate_as="abandonment"), {"CG-04-15"}),
        "flagger": (Dials(base_error=0.30, severity_cp=100,
                          terminate_as="timeout"), {"CG-18-11"}),
    }
    for label, (dials, want) in cases.items():
        got = _fired(label, dials)
        assert want <= got, "%s did not set off %s (got %s)" % (label, want,
                                                               got)
    clean = _fired("clean_control", Dials(base_error=0.02,
                                          base_seconds=25.0))
    assert not clean, "the clean control set off %s" % clean


@needs_bank
def test_a_fast_requeue_alone_is_NOT_tilt():
    """The clause is explicit that losses alone are not evidence, so the
    multi-signal rule has to hold: requeue without the quality drop must
    leave CG-04-04 silent."""
    from services.detector_test_harness import Dials
    only_requeue = _fired("requeue_only",
                          Dials(base_error=0.10, severity_cp=100,
                                requeue_fast_after_loss=0.03))
    assert "CG-04-03" in only_requeue
    assert "CG-04-04" not in only_requeue, (
        "CG-04-04 fired on a fast requeue with no quality drop")

    both = _fired("requeue_and_decline",
                  Dials(base_error=0.10, severity_cp=100,
                        requeue_fast_after_loss=0.03, after_a_loss=0.70))
    assert "CG-04-04" in both, "CG-04-04 missed both signals together"


@needs_bank
def test_the_threshold_survives_the_behaviour_passing_half_his_games():
    """THE contamination test.

    revenge_only loses 111 of 200 games and requeues fast after every
    one, so MORE THAN HALF of all gaps are the fast gap. Under the old
    rule -- threshold from the overall median -- the median WAS the fast
    gap, the cut fell below every gap, and the detector reported nothing:
    the behaviour vanished precisely by becoming his norm. Measured on
    the gaps following a win or a draw instead, it is still there.
    """
    from services.detector_test_harness import Dials
    got = _fired("more_than_half", Dials(base_error=0.10, severity_cp=100,
                                         requeue_fast_after_loss=0.03))
    assert "CG-04-03" in got, (
        "the pattern vanished once it covered more than half his games, "
        "which is the overall-median contamination returning")


@needs_bank
def test_a_player_who_almost_never_wins_SKIPS_and_says_why():
    """The honest limit of the fix. If he loses 198 of 200 games there
    are only 2 post-win gaps, and "his normal" cannot be measured from
    two. That must be a skip with the arm sizes named -- never a quiet
    nothing, and never a verdict built on two games.
    """
    from services.detector_test_harness import Dials
    c = _synth("almost_always_loses",
               Dials(base_error=0.45, severity_cp=100,
                     requeue_fast_after_loss=0.03, after_a_loss=0.80))
    out = run_player_detectors(
        PlayerContext(user_id="almost_always_loses",
                      player_data=c.player_data), only=["CG-04-03"])
    assert not out["fired"], "fired on a baseline of two games"
    assert "CG-04-03" in out["skipped"], out
    reason = out["skipped"]["CG-04-03"]
    assert "following a win or draw" in reason, reason
    assert "need" in reason, reason
