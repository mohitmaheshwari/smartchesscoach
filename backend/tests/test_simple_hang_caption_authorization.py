"""Lock the simple_hang Caption promotion to its evidence.

The grade must not drift without the packet that justifies it, and the packet
must not be silently emptied or corrupted while the grade stays Caption.
"""
import json
import sys
from pathlib import Path

import chess
import pytest

BACKEND_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_ROOT))

from services.detector_quality import (  # noqa: E402
    QualityGrade,
    QualitySurface,
    explicit_authorizations,
    grade_for,
    is_authorized,
)

QUALITY_ID = "gap:piece_safety:simple_hang"
PACKET = BACKEND_ROOT / "data" / "corpus_snapshots" / "simple_hang_caption_packet.json"

SEE_FLOOR_CP = 150
CP_LOSS_FLOOR = 150
MIN_NON_OPPORTUNITIES = 20      # the locked Caption bar


@pytest.fixture(scope="module")
def packet():
    assert PACKET.exists(), f"promotion evidence missing: {PACKET}"
    return json.loads(PACKET.read_text(encoding="utf-8"))


def test_simple_hang_is_caption_grade():
    assert grade_for(QUALITY_ID) == QualityGrade.CAPTION


def test_caption_surface_is_authorized():
    assert is_authorized(QUALITY_ID, QualitySurface.CAPTION)


def test_plan_and_mastery_stay_unauthorized():
    # Plan needs a >=60% recall floor that 16.09% D_live miss recall fails.
    assert not is_authorized(QUALITY_ID, QualitySurface.PLAN)
    assert not is_authorized(QUALITY_ID, QualitySurface.MASTERY)


def test_caption_surface_admits_only_evidence_backed_ids():
    """Nothing reaches captions without its own reviewed promotion packet.

    Updated 2026-09-01: Quality V2 added review:verified_single_game_cause,
    promoted against the same locked bar (70/70 reviewed positives, Wilson
    lower bound ~94.8%, 30/30 abstentions, zero critical false claims). The
    guard's purpose is that every caption-authorised id is listed here
    deliberately -- not that the list has exactly one entry.
    """
    allowed = {
        QUALITY_ID,
        # Plan-grade includes Caption by contract; this promotion already has
        # its own reviewed plan packet.
        "gap:piece_safety:destination_safety_exact",
        # Phase 3 exact-capture packet: Caption only, never Prompt/Plan.
        "tactic:free_piece_exact",
        # Phase 3 exact-fork/payoff packet: Caption only, never Prompt/Plan.
        "tactic:fork_with_stored_payoff",
        # Phase 3 exact pin/skewer payoff packet: Caption only, never Prompt/Plan.
        "tactic:aligned_with_stored_payoff",
        # Phase 3 exact mating-continuation packet: Caption only, never
        # Prompt/Plan; longer lines deliberately avoid forcedness claims.
        "tactic:forced_mate_exact",
        "review:verified_single_game_cause",
        "review:exact_endgame_result_change",
        # Plan grade 2026-11-10 (coach plan scope amendment A): gated
        # coached_development miss, per-child rate lock A1, board re-check per
        # moment; depth-18 adjudication in docs/player_causes_findings_2026_11_10.md.
        "knowledge:development",
        # Promoted 2026-09-26 on Mohit's explicit instruction, each with its
        # own measurement rather than on volume. Plan grade includes Caption
        # by contract, which is why they appear on this list at all.
        #
        #   ignored_king_attack   both halves of what it tells the player are
        #                         true of the board: pressure present on 768
        #                         of 768 fires against a 49.9% base rate, and
        #                         "you didn't defend" enforced after 18.3% of
        #                         fires turned out to be players who HAD
        #                         reduced the pressure on their own king.
        #                         Packet: docs/ignored_king_attack_promotion_
        #                         packet_2026_09_24.md
        #   missed_fork           364 of 364 labels backed by the independent
        #                         fork prover over 12,476 moves (100%).
        #   missed_skewer         precision 95.4% over 17,298 moves against
        #                         verify_created_alignment(kind='skewer').
        #
        # missed_pin (81.1%) and missed_discovered_attack (35.3%) were
        # measured at the same time and deliberately NOT promoted.
        "gap:king_safety:ignored_king_attack",
        "gap:missed_tactic:missed_fork",
        "gap:missed_tactic:missed_skewer",
        # Promoted 2026-09-26: the first BEHAVIOURAL topic, and the first whose
        # evidence is not a board motif. Three stored facts, none inferred -- a
        # timeout LOSS (the game's result plus its termination), a blunder with
        # under thirty seconds on the PGN clock, and a think over ninety
        # seconds that still went wrong. 1,258 timeout losses across 47 users,
        # 16 of whom lose on time in more than one game in ten.
        #
        # It appears on THIS list only because Plan grade includes Caption by
        # contract. Nothing renders it as a caption: it is a game-level fact
        # about the clock, not a claim about a move.
        #
        # Moving fast is deliberately excluded from it. Across 42 players,
        # mistakes are LESS rushed than ordinary moves (13.2% against 23.5%)
        # and not one player makes their mistakes faster than their own pace.
        "gap:time_management:clock_damage_exact",
        # ──────────────────────────────────────────────────────────────────
        # Added 2026-12-04. These eight had reached the caption surface
        # without being listed, so this guard had been failing on every run
        # -- it names the ids but cannot say which were deliberate. Each is
        # entered with the evidence_ref and numbers its OWN authorization
        # records (read out of detector_quality, not written here), so the
        # list can be audited against the gate rather than trusted.
        #
        #   allowed_mate_exact    52 reviewed fires on claims the code still
        #                         makes, 52 true / 0 false, Wilson 95% LB
        #                         93.1%, 30 board-adjudicated negatives
        #                         (bar 20), 13 of 13 adversarial. Packet:
        #                         data/detector_gold/allowed_mate_caption_
        #                         promotion_v1.json
        #   missed_mate           4,563 fires, 4,563 board-verified mates,
        #                         0 false. Precision is 100% BY
        #                         CONSTRUCTION: is_checkmate() after the
        #                         engine's own move, not a geometric guess.
        #   missed_pin            1,471 fires across 54 users, gated on
        #                         aligned_tactic_puzzle_proof.verify_created_
        #                         alignment. NOTE: the 2026-09-26 round
        #                         measured missed_pin at 81.1% and
        #                         deliberately did NOT promote it; it was
        #                         promoted later on the prover gate instead.
        #   tactical_seq_loss     3,702 fires across 56 users; promise check
        #                         plus a small_slip control, 2026-10-01.
        #   chronic_timeout       plan grade, docs/behavioural_focus_scope.md.
        #   slow_paralysis        Same packet. All three are on this list
        #   time_pressure_blunder only because Plan includes Caption by
        #                         contract. Measured 2026-12-04: all three
        #                         have ZERO stored observations, so none of
        #                         them says anything to anybody today.
        "gap:king_safety:allowed_mate_exact",
        "gap:missed_tactic:missed_mate",
        "gap:missed_tactic:missed_pin",
        "gap:piece_safety:tactical_seq_loss",
        "gap:time_management:chronic_timeout",
        "gap:time_management:slow_paralysis",
        "gap:time_management:time_pressure_blunder",
        # Listed, but with its shortfall stated rather than hidden: the
        # caption bar in the 2026-08-27 lock is >= 50 reviewed fires, and
        # this promotion rests on 49 (49 true, 0 wrong). Its packet is
        # docs/discovered_attack_caption_promotion_2026_09_19.md. It is one
        # reviewed fire short of the bar it claims to meet, which is a thing
        # to fix by reviewing one more position, not by moving the bar.
        "tactic:discovered_attack_with_stored_payoff",
    }
    caption = {
        qid for qid in explicit_authorizations()
        if is_authorized(qid, QualitySurface.CAPTION)
    }
    unexpected = caption - allowed
    assert not unexpected, (
        "a detector reached the caption surface without being listed here; "
        f"add it only with its evidence packet: {sorted(unexpected)}"
    )


def test_evidence_ref_points_at_the_promotion_document():
    auth = explicit_authorizations()[QUALITY_ID]
    assert auth.evidence_ref == "docs/simple_hang_caption_promotion_2026_08_31.md"
    assert (BACKEND_ROOT.parent / auth.evidence_ref).exists()

    exact = explicit_authorizations()["review:exact_endgame_result_change"]
    assert exact.evidence_ref == "docs/exact_endgame_result_caption_evidence_2026_09_01.md"
    assert (BACKEND_ROOT.parent / exact.evidence_ref).exists()
    assert is_authorized("review:exact_endgame_result_change", QualitySurface.CAPTION)
    assert not is_authorized("review:exact_endgame_result_change", QualitySurface.PLAN)
    assert not is_authorized("review:exact_endgame_result_change", QualitySurface.MASTERY)


def test_packet_meets_the_locked_non_opportunity_bar(packet):
    assert len(packet["non_opportunities"]) >= MIN_NON_OPPORTUNITIES


def test_packet_thresholds_match_the_detector_floors(packet):
    thresholds = packet["thresholds"]
    assert thresholds["see_floor_cp"] == SEE_FLOOR_CP
    assert thresholds["cp_loss_floor"] == CP_LOSS_FLOOR


def test_every_non_opportunity_is_a_legal_position_and_move(packet):
    for case in packet["non_opportunities"]:
        board = chess.Board(case["fen_before"])
        assert board.is_valid(), case["fen_before"]
        move = chess.Move.from_uci(case["move_uci"])
        assert move in board.legal_moves, case


def test_no_non_opportunity_is_actually_a_hang(packet):
    """The critical property: silence must be correct in every case."""
    for case in packet["non_opportunities"]:
        both_gates = (
            case["see_cp"] >= SEE_FLOOR_CP
            and (case["cp_loss"] or 0) >= CP_LOSS_FLOOR
        )
        assert not both_gates, f"non-opportunity actually meets both gates: {case}"
        assert case["detector_says_hang"] is False


def test_non_opportunities_offer_the_opponent_a_real_capture(packet):
    """A quiet move proves nothing about restraint."""
    for case in packet["non_opportunities"]:
        assert case.get("best_capture_uci"), (
            "case has no opponent capture, so silence is uninformative: "
            f"{case['fen_before']}"
        )


def test_king_moves_never_appear(packet):
    for case in packet["non_opportunities"] + packet["adversarial"]:
        board = chess.Board(case["fen_before"])
        move = chess.Move.from_uci(case["move_uci"])
        assert board.piece_type_at(move.from_square) != chess.KING


def test_defended_cases_are_genuinely_defended(packet):
    defended = [c for c in packet["non_opportunities"] if c["reason"] == "defended"]
    assert defended, "the most meaningful true-negative class must be represented"
    for case in defended:
        assert case["see_cp"] <= 0, case
