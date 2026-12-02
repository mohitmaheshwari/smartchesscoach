"""The leakage gate: nothing that predicts a decision may read its outcome.

P0 of the 2026-12-02 technical rulings, in their words:

    Reject current is_critical/cp_loss tautology as P0. Quarantine
    dependent captions/grades immediately. [...] do not simply rename
    old field.

    Pre-move inputs must exclude actual move, current error, outcome,
    future. Retrospective event adjudication and supervised training
    LABELS can and should use outcomes; no leakage into predictors.

WHY THIS FILE EXISTS RATHER THAN A COMMENT. `is_critical` is set by four
triggers in analysis_interpreter.py and every one reads what the move
turned out to be:

    1. cp_loss >= 100, or evaluation in (blunder, mistake)      line 440
    2. a mate swing read off mate_info after the move            line 466
    3. an eval swing >= 120, i.e. a turning point                line 475
    4. a cognitive-gap analysis of the move that was played      line 486

Measured in stored prod data 2026-11-30: 100% of >=100cp errors are
marked critical, and 90.6% of critical moves are >=100cp errors. So "he
errs more in critical positions" means "he errs more where he erred".
That produced a measured +57.87pp artifact.

The field is kept, because retrospective description is legitimate. What
these tests forbid is conditioning on it.
"""

from __future__ import annotations

import os
import sys

import pytest

_BACKEND = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if _BACKEND not in sys.path:
    sys.path.insert(0, _BACKEND)

from services.behaviour_conditioned_rate import (          # noqa: E402
    RETROSPECTIVE_SLICES, SLICES, OutcomeLeakage,
    assert_no_outcome_leakage)
from services.move_observation_deriver import (            # noqa: E402
    RETROSPECTIVE_OBSERVATION_KEYS)


# ---------------------------------------------------------------------
# the register itself
# ---------------------------------------------------------------------

def test_the_critical_slices_are_marked_retrospective():
    assert "critical" in RETROSPECTIVE_SLICES
    assert "not_critical" in RETROSPECTIVE_SLICES


def test_the_complement_is_marked_too():
    """The complement of a tautology is also a tautology: 'not critical'
    means 'he did not err badly here'. Marking only the positive side
    would leave the same circularity reachable by inversion."""
    assert "not_critical" in RETROSPECTIVE_SLICES


def test_every_marked_slice_actually_exists():
    for name in RETROSPECTIVE_SLICES:
        assert name in SLICES, name


def test_the_outcome_keys_are_registered():
    assert {"is_critical", "critical_reason",
            "found_best_in_critical"} <= RETROSPECTIVE_OBSERVATION_KEYS


# ---------------------------------------------------------------------
# the guard
# ---------------------------------------------------------------------

def test_the_guard_refuses_an_outcome_slice():
    with pytest.raises(OutcomeLeakage) as exc:
        assert_no_outcome_leakage(["rushed", "critical"])
    assert "critical" in str(exc.value)
    assert "circular" in str(exc.value)


def test_the_guard_passes_clean_slices():
    assert_no_outcome_leakage(["rushed", "losing", "opponent_stronger"]) is None


def test_the_guard_names_the_context_in_its_message():
    """So a reader of the traceback knows which caller broke the rule."""
    with pytest.raises(OutcomeLeakage) as exc:
        assert_no_outcome_leakage(["critical"], context="difficulty model")
    assert "difficulty model" in str(exc.value)


def test_the_guard_catches_every_marked_slice():
    for name in sorted(RETROSPECTIVE_SLICES):
        with pytest.raises(OutcomeLeakage):
            assert_no_outcome_leakage([name])


# ---------------------------------------------------------------------
# the pre-move bus must not be able to see any of it
# ---------------------------------------------------------------------

def test_the_move_context_exposes_no_outcome_field():
    """A detector reading ctx.<field> must not be able to reach the
    outcome. MoveContext carries `row`, the stored analysis row, which
    DOES contain is_critical -- that is the hole this test documents,
    and the next test pins what currently reaches through it."""
    from services.detector_bus import MoveContext
    fields = set(getattr(MoveContext, "__dataclass_fields__", {}))
    for key in RETROSPECTIVE_OBSERVATION_KEYS:
        assert key not in fields, key


def test_no_registered_detector_reads_an_outcome_key():
    """The real gate. Any detector that conditions on is_critical,
    critical_reason or found_best_in_critical is making a circular claim,
    and the 6 catalogue rows that wanted to are correctly WAIVED rather
    than built on it.
    """
    import inspect

    import services.detector_catalogue  # noqa: F401
    from services.detector_bus import registry

    offenders = []
    for did, spec in sorted(registry().items()):
        try:
            src = inspect.getsource(spec.fn)
        except (OSError, TypeError):
            continue
        body = src.split('"""', 2)[-1]        # docstrings may discuss it
        for key in RETROSPECTIVE_OBSERVATION_KEYS:
            if key in body:
                offenders.append((did, key))
    assert not offenders, (
        "these registered detectors read an outcome-derived field, which "
        "makes their claim circular: %s" % offenders)


def test_the_six_rows_that_need_premove_criticality_are_still_waived():
    """They must not be quietly built on the tautological field while a
    real pre-move measure does not exist."""
    import json
    path = os.path.join(_BACKEND, "data", "detector_waivers.json")
    with open(path, encoding="utf-8") as fh:
        waived = {w["id"] for w in json.load(fh)["waivers"]}
    for did in ("CG-01-12", "CG-02-02", "CG-03-10",
                "CG-18-02", "CG-18-03", "CG-18-04"):
        assert did in waived, (
            "%s depends on pre-move criticality, which does not exist "
            "yet; it must stay waived rather than read is_critical" % did)
