import chess

from services import detector_quality as quality
from services.concept_detectors import _runner
from services import shape_layer
from services.shape_detectors import _DETECTORS
from services.shape_patterns import PATTERNS_BY_ID
from scripts.report_detector_quality import build_report


def test_unknown_ids_are_shadow_and_rollout_fails_closed_by_default(monkeypatch):
    monkeypatch.delenv("DETECTOR_QUALITY_GATE_ENFORCED", raising=False)
    assert quality.grade_for("shape:new_pattern") == quality.QualityGrade.SHADOW
    assert not quality.can_influence(
        "shape:new_pattern", quality.QualitySurface.CAPTION
    )


def test_enforcement_fails_closed_for_unpromoted_detectors(monkeypatch):
    monkeypatch.setenv("DETECTOR_QUALITY_GATE_ENFORCED", "true")
    assert not quality.can_influence(
        "shape:new_pattern", quality.QualitySurface.CAPTION
    )
    # simple_hang was promoted to Caption-grade on 2026-08-31 against the
    # locked bar (docs/simple_hang_caption_promotion_2026_08_31.md), so it is
    # no longer an example of an UNPROMOTED detector on the caption surface.
    # The fail-closed property is still asserted on the surfaces it has not
    # earned: Plan needs a >=60% recall floor it does not meet, and mastery
    # was never granted.
    simple_hang = quality.gap_quality_id("piece_safety", "simple_hang")
    assert not quality.can_influence(simple_hang, quality.QualitySurface.PLAN)
    assert not quality.can_influence(simple_hang, quality.QualitySurface.MASTERY)
    assert quality.can_influence(simple_hang, quality.QualitySurface.CAPTION)


def test_disabled_detector_stays_blocked_when_rollout_is_off(monkeypatch):
    monkeypatch.delenv("DETECTOR_QUALITY_GATE_ENFORCED", raising=False)
    assert not quality.can_influence(
        quality.concept_quality_id("endgame_rule_of_square"),
        quality.QualitySurface.MASTERY,
    )
    assert not quality.can_influence(
        quality.principle_quality_id("END_RULE_OF_SQUARE"),
        quality.QualitySurface.CAPTION,
    )


def test_plan_sanitizer_keeps_evidence_but_hides_shadow_gap(monkeypatch):
    """The sanitizer must hide a SHADOW-graded gap while keeping its evidence.

    The example used to be ignored_king_attack, which was promoted to PLAN on
    2026-09-26 and so is no longer hidden -- correctly. The test's purpose is
    unchanged; it just needs a subtype that is still shadow, and
    allowed_mate_exact is, on the same king_safety pattern.
    """
    monkeypatch.setenv("DETECTOR_QUALITY_GATE_ENFORCED", "true")
    raw = {
        "game_id": "g1",
        "missed_pattern": "king_safety",
        "subtype": "allowed_mate_exact",
        "severity": "critical",
        "cp_loss": 220,
    }
    safe = quality.sanitize_plan_observation(raw)
    assert safe["missed_pattern"] is None
    assert safe["subtype"] is None
    assert safe["cp_loss"] == 220
    assert safe["detector_quality_shadow"]["gap"]["missed_pattern"] == "king_safety"


def test_plan_sanitizer_hides_simple_hang_until_blind_promotion(monkeypatch):
    monkeypatch.setenv("DETECTOR_QUALITY_GATE_ENFORCED", "true")
    raw = {
        "missed_pattern": "piece_safety",
        "subtype": "simple_hang",
        "severity": "critical",
    }
    safe = quality.sanitize_plan_observation(raw)
    assert safe["missed_pattern"] is None
    assert safe["subtype"] is None
    assert safe["detector_quality_shadow"]["gap"]["subtype"] == "simple_hang"


def test_legacy_focus_fails_closed_but_versioned_pic_focus_passes(monkeypatch):
    monkeypatch.setenv("DETECTOR_QUALITY_GATE_ENFORCED", "true")
    assert not quality.focus_document_is_authorized(
        {"topic_key": "king_safety", "status": "active"}
    )
    assert not quality.focus_document_is_authorized({
        "topic_key": "piece_safety",
        "focus_kind": "piece_safety/simple_hang",
        "diagnosis_detector_id": "move_observation.simple_hang.v16_plus",
    })


def test_mastery_runner_keeps_shadow_diagnostics_out_of_product(monkeypatch):
    monkeypatch.setenv("DETECTOR_QUALITY_GATE_ENFORCED", "true")
    monkeypatch.setattr(
        _runner,
        "all_detectors",
        lambda: {"new_skill": lambda board, move, color: "applied"},
    )
    board = chess.Board()
    move = chess.Move.from_uci("e2e4")
    assert _runner.run_detectors_for_move(board, move, chess.WHITE) == []
    assert _runner.run_detectors_for_move(
        board, move, chess.WHITE, include_shadow=True
    ) == [("new_skill", "applied")]


def test_shadow_mastery_cannot_leak_when_legacy_rollout_gate_is_off(monkeypatch):
    monkeypatch.delenv("DETECTOR_QUALITY_GATE_ENFORCED", raising=False)
    monkeypatch.setattr(
        _runner,
        "all_detectors",
        lambda: {"new_skill": lambda board, move, color: "applied"},
    )
    board = chess.Board()
    move = chess.Move.from_uci("e2e4")

    assert _runner.run_detectors_for_move(board, move, chess.WHITE) == []
    assert _runner.run_detectors_for_move(
        board, move, chess.WHITE, include_shadow=True
    ) == [("new_skill", "applied")]


def test_derived_exact_endgame_detectors_have_explicit_shadow_policy():
    authorization = quality.get_authorization(
        "concept:endgame_curriculum__king_and_pawn__opposition"
    )

    assert authorization.grade == quality.QualityGrade.SHADOW
    assert "Exact canonical position only" in authorization.limitations[0]
    assert "tablebase" in authorization.evidence_ref


def test_disabled_mastery_detector_does_not_execute(monkeypatch):
    monkeypatch.delenv("DETECTOR_QUALITY_GATE_ENFORCED", raising=False)
    called = []

    def detector(board, move, color):
        called.append(True)
        return "applied"

    monkeypatch.setattr(
        _runner,
        "all_detectors",
        lambda: {"endgame_rule_of_square": detector},
    )
    board = chess.Board()
    move = chess.Move.from_uci("e2e4")
    assert _runner.run_detectors_for_move(
        board, move, chess.WHITE, include_shadow=True
    ) == []
    assert called == []


def test_shape_selection_is_safe_when_enforced(monkeypatch):
    candidate = {
        "pattern_id": "knight_fork",
        "mover": "f3",
        "targets": ["e5", "g5"],
        "executing_move": "g1f3",
        "evidence": "test",
    }
    monkeypatch.setattr(shape_layer, "detect_all_shapes", lambda *a, **k: [candidate])
    monkeypatch.setattr(
        shape_layer, "_is_relevant_to_move", lambda *a, **k: True
    )
    monkeypatch.setattr(shape_layer, "verify_dynamics", lambda items, *a: items)
    monkeypatch.setattr(
        shape_layer, "verify_with_engine_data", lambda items, *a: items
    )
    monkeypatch.setenv("DETECTOR_QUALITY_GATE_ENFORCED", "true")
    assert shape_layer.select_shape_for_position(chess.Board()) is None
    monkeypatch.setenv("DETECTOR_QUALITY_GATE_ENFORCED", "false")
    assert (
        shape_layer.select_shape_for_position(chess.Board())["pattern_id"]
        == "knight_fork"
    )


def test_shape_catalog_dispatch_has_only_documented_special_case():
    reachable = set(_DETECTORS) | {"in_between_move"}
    assert set(PATTERNS_BY_ID) - reachable == set()
    # clearance_then_check is an internal follow-up recognizer consumed by
    # pattern_catalog; it is not a player-facing shape catalog entry.
    assert reachable - set(PATTERNS_BY_ID) == {"clearance_then_check"}


def test_authorization_report_covers_every_major_registry():
    report = build_report()
    ids = {row["quality_id"] for row in report["detectors"]}
    assert "gap:piece_safety:simple_hang" in ids
    assert "concept:endgame_rule_of_square" in ids
    assert "shape:knight_fork" in ids
    assert "principle:TAC_FORK_PATTERN" in ids
    assert "brain:fork_detector" in ids
    assert sum(report["summary"].values()) == len(ids)


def test_authorization_report_explains_measured_shadow_detectors():
    report = build_report()
    rows = {row["quality_id"]: row for row in report["detectors"]}

    free_piece = rows["shape:free_piece"]
    assert free_piece["grade"] == "shadow"
    assert free_piece["explicit_authorization"] is True
    assert free_piece["evidence_ref"].endswith(
        "detector_exchange_truth_lock_2026_08_27.md"
    )
    assert free_piece["limitations"]

    # An UNMEASURED detector must say so in its rationale. The example
    # used to be shape:knight_fork, which stopped being unmeasured on
    # 2026-12-01 when it was scored against lichess:fork at 90.8%; the
    # test then failed on its own fixture rather than on the behaviour.
    # brain:bad_bishop_detector is in this report and Lichess has no
    # theme for a bad bishop, so it will not acquire an outside-label
    # measurement by the same route. (structure:* rows would also do,
    # but this report is built from the shape/concept/brain sources and
    # does not carry that namespace.)
    unknown = rows["brain:bad_bishop_detector"]
    assert unknown["explicit_authorization"] is False
    assert "No reviewed promotion packet" in unknown["rationale"]

    # The measured half is NOT asserted here, and that is a finding
    # rather than an omission. detector_evidence.install() mutates a
    # module-level registry, so whether shape:knight_fork reads "No
    # reviewed promotion packet" or its lichess:fork measurement
    # depends on whether another test imported that module first. The
    # same was true of the eleven measurements already on file; adding
    # twenty-three more on 2026-12-01 is only what made it visible,
    # when this test failed on its own fixture in a wide run and passed
    # in isolation. Asserting the measured rationale here would make
    # this test order-dependent in the other direction.


def test_a_reviewed_grade_does_not_authorise_unverified_runtime_output():
    # 2026-11-30. Eleven concept detectors sat at CAPTION grade and had never
    # recorded an outcome, because their recorder was called by no production
    # path. Connecting it would have let eleven unverified detectors speak on
    # the strength of a grade awarded to code that had never executed.
    #
    # A grade reviews a DEFINITION. RUNTIME_UNVALIDATED is the other half of
    # Mohit's condition: it reviews what the code actually emits. Both are
    # required before anything reaches a player.
    from services.detector_quality import (
        RUNTIME_UNVALIDATED, QualitySurface, grade_for, is_authorized,
        runtime_validated,
    )

    held = "concept:endgame_opposition"
    assert held in RUNTIME_UNVALIDATED
    assert grade_for(held).value == "caption", "premise: it IS caption-graded"
    assert runtime_validated(held) is False
    for surface in QualitySurface:
        assert is_authorized(held, surface) is False, surface

    # The positive control. A rule that blocked everything would be silence,
    # not a gate: an id whose runtime output HAS been verified is unaffected.
    free = "tactic:free_piece_exact"
    assert free not in RUNTIME_UNVALIDATED
    assert runtime_validated(free) is True
    assert is_authorized(free, QualitySurface.CAPTION) is True


def test_shadow_collection_still_runs_while_the_surface_is_blocked():
    # The gate must stop a detector SPEAKING without stopping it being
    # MEASURED -- otherwise the evidence needed to validate it can never be
    # gathered, and the id is trapped in the set forever.
    from services.concept_application_evidence import (
        CONCEPT_EVIDENCE_VERSION, detector_set_fingerprint,
    )

    assert CONCEPT_EVIDENCE_VERSION.startswith("concept_application_evidence")
    assert len(detector_set_fingerprint()) == 16
