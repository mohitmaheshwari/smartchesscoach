"""CG-15-06, CG-15-08, CG-24-02 -- and their three falsifiers.

None of these rows has an outside label set, so the falsifier each one
arrived with is the only independent check available. Each is tested
here against the spec's own wording, quoted in the test name or body.
"""

from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services.detector_bus import PlayerContext, run_player_detectors  # noqa: E402
from services.detector_probe import ProbeAttempt, ProbeItem            # noqa: E402
import services.detector_cognitive_rows as cog                         # noqa: E402

FEN = "r3k2r/ppp2ppp/8/3N4/8/8/PPP2PPP/R3K2R w - - 0 1"
SRC = "test fixture, verified in code"


def _ctx(items, attempts, user="u1"):
    return PlayerContext(user_id=user,
                         probes={"items": {i.item_id: i for i in items},
                                 "attempts": list(attempts)})


def _run(row, items, attempts):
    out = run_player_detectors(_ctx(items, attempts), only=[row])
    return out


# =====================================================================
# the bus contract
# =====================================================================

def test_a_probe_row_is_skipped_with_a_reason_when_there_is_no_probe_data():
    """Not silently absent. A missing verdict and a clean verdict are
    different facts."""
    out = run_player_detectors(PlayerContext(user_id="u1"),
                               only=["CG-15-06", "CG-15-08", "CG-24-02"])
    assert set(out["skipped"]) == {"CG-15-06", "CG-15-08", "CG-24-02"}
    for reason in out["skipped"].values():
        assert "probes" in reason
    assert out["fired"] == {}
    assert out["errors"] == {}


def test_all_three_rows_are_registered_at_player_scope():
    from services.detector_bus import registry
    reg = registry()
    for did in ("CG-15-06", "CG-15-08", "CG-24-02"):
        assert did in reg, did
        assert reg[did].scope == "player"
        assert "probes" in reg[did].needs


# =====================================================================
# CG-15-06 -- "Correct own move plus misses strongest reply =>
#              robust move credit only, not awareness."
# =====================================================================

def _reply_items(n=4, controls=1):
    items = [ProbeItem(item_id="rp%d" % k, row_ids=("CG-15-06",),
                       task="opponent_reply", fen=FEN,
                       accept=("Nxc7+",), truth_source=SRC)
             for k in range(n)]
    items += [ProbeItem(item_id="rc%d" % k, row_ids=("CG-15-06",),
                        task="opponent_reply", fen=FEN, accept=(),
                        answer_is_none=True, control_kind="near_miss",
                        truth_source=SRC)
              for k in range(controls)]
    return items


def test_naming_the_strongest_reply_demonstrates_awareness():
    items = _reply_items()
    attempts = [ProbeAttempt(item_id="rp%d" % k, user_id="u1", answer="d5c7")
                for k in range(4)]
    attempts.append(ProbeAttempt(item_id="rc0", user_id="u1",
                                 answered_none=True))
    out = _run("CG-15-06", items, attempts)
    p = out["fired"]["CG-15-06"]
    assert p["awareness_demonstrated"] is True
    assert p["evidence_mode"] == "EXERCISE"


def test_missing_the_strongest_reply_withholds_awareness():
    """THE FALSIFIER. He answers every item with a legal but not-strongest
    reply. The row must not award awareness, however good his own move
    was -- it never sees his own move at all."""
    items = _reply_items()
    attempts = [ProbeAttempt(item_id="rp%d" % k, user_id="u1", answer="Nb4")
                for k in range(4)]
    attempts.append(ProbeAttempt(item_id="rc0", user_id="u1",
                                 answered_none=True))
    out = _run("CG-15-06", items, attempts)
    p = out["fired"]["CG-15-06"]
    assert p["awareness_demonstrated"] is False


def test_the_row_states_that_it_never_reads_the_players_own_move():
    items = _reply_items()
    attempts = [ProbeAttempt(item_id="rp%d" % k, user_id="u1", answer="d5c7")
                for k in range(4)]
    attempts.append(ProbeAttempt(item_id="rc0", user_id="u1",
                                 answered_none=True))
    p = _run("CG-15-06", items, attempts)["fired"]["CG-15-06"]
    assert "never" in p["reads"]
    assert p["robust_execution_credit"] == "not_measured_here"


def test_no_reply_probe_served_is_a_skip_not_a_pass():
    other = ProbeItem(item_id="z", row_ids=("CG-99-99",), task="board_move",
                      fen=FEN, accept=("Nxc7+",), truth_source=SRC)
    out = _run("CG-15-06", [other], [])
    assert "CG-15-06" in out["skipped"]
    assert "opponent-reply" in out["skipped"]["CG-15-06"]


# =====================================================================
# CG-15-08 -- "Submit different move in same equivalence class; no
#              omission. Omit distinct only-saving class => miss."
# =====================================================================

def _gen_item(item_id):
    """One task: two required classes, two moves each."""
    return ProbeItem(
        item_id=item_id, row_ids=("CG-15-08",), task="candidate_generation",
        fen=FEN, accept=("Nxc7+", "Nf6+", "Nb6", "Ne7"),
        truth_source=SRC,
        required_classes=("fork_the_king", "develop_the_knight"),
        class_of_move={"Nxc7+": "fork_the_king", "Nf6+": "fork_the_king",
                       "Nb6": "develop_the_knight",
                       "Ne7": "develop_the_knight"},
    )


def test_a_different_move_in_the_same_class_is_not_an_omission():
    """THE FALSIFIER, first half. He names Nf6+ not Nxc7+, and Ne7 not
    Nb6. Both required classes are covered, so nothing is omitted."""
    items = [_gen_item("g%d" % k) for k in range(4)]
    attempts = [ProbeAttempt(item_id="g%d" % k, user_id="u1",
                             answers=("Nf6+", "Ne7"), done=True)
                for k in range(4)]
    out = _run("CG-15-08", items, attempts)
    assert out["fired"] == {}            # no fire == no omission found
    assert out["skipped"] == {}


def test_omitting_a_whole_class_is_a_miss():
    """THE FALSIFIER, second half."""
    items = [_gen_item("g%d" % k) for k in range(4)]
    attempts = [ProbeAttempt(item_id="g%d" % k, user_id="u1",
                             answers=("Nxc7+", "Nf6+"), done=True)
                for k in range(4)]
    p = _run("CG-15-08", items, attempts)["fired"]["CG-15-08"]
    assert p["classes_omitted"] == 4         # develop_the_knight, 4 tasks
    assert all(x.endswith(":develop_the_knight") for x in p["omitted"])
    assert p["classes_required"] == 8


def test_an_unfinished_task_is_never_read_as_an_omission():
    """He never pressed done, so an empty answer set is not a finding."""
    items = [_gen_item("g%d" % k) for k in range(4)]
    attempts = [ProbeAttempt(item_id="g%d" % k, user_id="u1",
                             answers=(), done=False) for k in range(4)]
    out = _run("CG-15-08", items, attempts)
    assert "CG-15-08" in out["skipped"]
    assert "unfinished" in out["skipped"]["CG-15-08"]


def test_the_denominator_is_classes_not_legal_moves():
    items = [_gen_item("g%d" % k) for k in range(4)]
    attempts = [ProbeAttempt(item_id="g%d" % k, user_id="u1",
                             answers=("Nxc7+",), done=True) for k in range(4)]
    p = _run("CG-15-08", items, attempts)["fired"]["CG-15-08"]
    assert p["eligible_denominator"] == \
        "required_candidate_classes_in_authored_tasks"
    # 2 classes x 4 tasks, not the 30-odd legal moves in the position.
    assert p["classes_required"] == 8


def test_one_completed_task_cannot_establish_the_trait():
    items = [_gen_item("g0")]
    attempts = [ProbeAttempt(item_id="g0", user_id="u1",
                             answers=("Nxc7+",), done=True)]
    out = _run("CG-15-08", items, attempts)
    assert "CG-15-08" in out["skipped"]
    assert "persistent trait" in out["skipped"]["CG-15-08"]


# =====================================================================
# CG-24-02 -- "Synthetic 80% confidence/80% observed calibration should
#              beat 90%/40%; change confidence only, correctness
#              unchanged."
# =====================================================================

def _cal_items(n):
    return [ProbeItem(item_id="k%d" % i, row_ids=("CG-24-02",),
                      task="board_move", fen=FEN, accept=("Nxc7+",),
                      truth_source=SRC) for i in range(n)]


def _cal_attempts(n, n_correct, confidence):
    out = []
    for i in range(n):
        out.append(ProbeAttempt(
            item_id="k%d" % i, user_id="u1",
            answer="d5c7" if i < n_correct else "Nb4",
            confidence=confidence, confidence_before_feedback=True))
    return out


def test_the_calibration_falsifier_holds_correctness_fixed():
    """THE FALSIFIER, exactly as written: change confidence only.

    Ten decisions, eight of them right in BOTH arms. Claiming 0.8 must
    score better than claiming 0.9, because only the claim differs.
    """
    items = _cal_items(10)
    good = _run("CG-24-02", items, _cal_attempts(10, 8, 0.8))
    bad = _run("CG-24-02", items, _cal_attempts(10, 8, 0.9))
    g = good["fired"]["CG-24-02"]
    b = bad["fired"]["CG-24-02"]
    assert g["n"] == b["n"] == 10
    assert g["brier"] < b["brier"], (g["brier"], b["brier"])


def test_claiming_ninety_while_getting_forty_scores_worse_than_eighty_eighty():
    """The spec's own pair of numbers, not a paraphrase of them."""
    items = _cal_items(10)
    cal_8080 = _run("CG-24-02", items, _cal_attempts(10, 8, 0.8))
    cal_9040 = _run("CG-24-02", items, _cal_attempts(10, 4, 0.9))
    assert cal_8080["fired"]["CG-24-02"]["brier"] < \
        cal_9040["fired"]["CG-24-02"]["brier"]


def test_overconfidence_shows_as_a_positive_gap():
    items = _cal_items(10)
    p = _run("CG-24-02", items, _cal_attempts(10, 4, 0.9))["fired"]["CG-24-02"]
    assert p["overconfident_bins"], p["bins"]
    for d in p["bins"].values():
        assert d["gap"] > 0


def test_speed_is_never_read_as_confidence():
    """Fast answers with no stated number yield no calibration at all."""
    items = _cal_items(10)
    attempts = [ProbeAttempt(item_id="k%d" % i, user_id="u1", answer="d5c7",
                             elapsed_s=0.4) for i in range(10)]
    out = _run("CG-24-02", items, attempts)
    assert "CG-24-02" in out["skipped"]


def test_confidence_after_feedback_is_not_a_calibration():
    items = _cal_items(10)
    attempts = [ProbeAttempt(item_id="k%d" % i, user_id="u1", answer="d5c7",
                             confidence=0.9,
                             confidence_before_feedback=False)
                for i in range(10)]
    out = _run("CG-24-02", items, attempts)
    assert "CG-24-02" in out["skipped"]


def test_too_few_decisions_abstains_rather_than_reporting_a_brier():
    items = _cal_items(3)
    out = _run("CG-24-02", items, _cal_attempts(3, 2, 0.8))
    assert "CG-24-02" in out["skipped"]
    assert str(cog.CALIBRATION_MIN_DECISIONS) in out["skipped"]["CG-24-02"]


def test_an_empty_calibration_is_not_a_perfect_score():
    """A Brier of 0 is flawless. On no data it must be None instead."""
    from services.detector_probe import calibration_from_attempts
    cal = calibration_from_attempts({}, [])
    assert cal["n"] == 0
    assert cal["brier"] is None


# =====================================================================
# no exercise row may claim real behaviour
# =====================================================================

@pytest.mark.parametrize("row,items,attempts", [
    ("CG-15-06", _reply_items(),
     [ProbeAttempt(item_id="rp%d" % k, user_id="u1", answer="d5c7")
      for k in range(4)] + [ProbeAttempt(item_id="rc0", user_id="u1",
                                         answered_none=True)]),
    ("CG-15-08", [_gen_item("g%d" % k) for k in range(4)],
     [ProbeAttempt(item_id="g%d" % k, user_id="u1", answers=("Nxc7+",),
                   done=True) for k in range(4)]),
    ("CG-24-02", _cal_items(10), _cal_attempts(10, 8, 0.8)),
])
def test_every_cognitive_payload_is_marked_exercise_only(row, items, attempts):
    p = _run(row, items, attempts)["fired"][row]
    assert p["evidence_mode"] == "EXERCISE"
    assert p["may_claim_real_behaviour"] is False
    assert p["eligible_denominator"]
