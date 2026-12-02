"""What a detector must prove before it may speak to a player.

A grade is bought with a measurement, and the measurement is stored here
beside the grade it bought: the label set, the sample size, the score, the
date, and the script that produced it. Not in a commit message, where it
cannot be audited six months later, and not in a person's memory.

THE BAR, stated so it can be argued with.

  CAPTION  needs recall >= 0.95 on n >= 200 against a label set WE DID NOT
           WRITE, **and** a negative control: the false-positive rate
           measured on positions the label set says are something else.
  SHADOW   everything else, including a detector with excellent recall and
           no negative control.

The negative control is not optional and it is the half that is usually
skipped. A detector that answers "yes" everywhere scores 100% recall. Mate
in one scored 300 of 300 on mateIn1 puzzles AND claimed a mate in 0 of 300
puzzles carrying no mate theme; the second number is what makes the first
mean anything. A rule with only the first number stays shadow no matter
how good it looks.

PRECEDENCE. These are consulted only after detector_quality's hand-written
table, so a reviewed human decision always beats an automatic promotion
and can be used to demote one. Nothing here can quietly overrule a person.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional

from services.detector_quality import (
    Authorization, QualityGrade, register_measured_authorization)

__all__ = ["Measurement", "MEASUREMENTS", "grade_from_measurement",
           "install"]

CAPTION_RECALL = 0.95
CAPTION_MIN_N = 200
CAPTION_MAX_FALSE_POSITIVE = 0.05


@dataclass(frozen=True)
class Measurement:
    """One detector's score against labels from outside this codebase."""
    quality_id: str
    detector_id: str
    label_set: str                      # e.g. "lichess:backRankMate"
    n: int
    recall: Optional[float] = None
    # the negative control: share of NON-matching positions it claimed
    control_label_set: Optional[str] = None
    control_n: Optional[int] = None
    false_positive_rate: Optional[float] = None
    measured_on: str = ""
    script: str = ""
    note: str = ""

    def has_negative_control(self) -> bool:
        return (self.control_n is not None and self.control_n >= 100
                and self.false_positive_rate is not None)


def grade_from_measurement(m: Measurement) -> QualityGrade:
    """The bar, applied. Deliberately boring and deliberately strict."""
    if m.recall is None or m.n < CAPTION_MIN_N:
        return QualityGrade.SHADOW
    if m.recall < CAPTION_RECALL:
        return QualityGrade.SHADOW
    if not m.has_negative_control():
        return QualityGrade.SHADOW
    if m.false_positive_rate > CAPTION_MAX_FALSE_POSITIVE:
        return QualityGrade.SHADOW
    return QualityGrade.CAPTION


def _rationale(m: Measurement) -> str:
    bits = ["%s on n=%d" % (m.label_set, m.n)]
    if m.recall is not None:
        bits.append("recall %.1f%%" % (100.0 * m.recall))
    if m.has_negative_control():
        bits.append("false positives %.1f%% on %s n=%d"
                    % (100.0 * m.false_positive_rate, m.control_label_set,
                       m.control_n))
    else:
        bits.append("NO negative control, so it stays shadow")
    if m.note:
        bits.append(m.note)
    return "; ".join(bits)


# --------------------------------------------------------------------------
# The record. Every entry is a number this repository actually produced,
# with the script that produced it, so any of them can be re-run.
# --------------------------------------------------------------------------

MEASUREMENTS: List[Measurement] = [
    # --- forced mate: the only two with BOTH halves measured so far -----
    Measurement(
        quality_id="shape:mate_in_one", detector_id="CG-09-01",
        label_set="lichess:mateIn1", n=300, recall=1.0,
        control_label_set="lichess puzzles carrying no mate theme",
        control_n=300, false_positive_rate=0.0,
        measured_on="2026-11-30",
        script="backend/scripts/prove_forced_mate.py",
        note="exhaustive search, 2.6 ms/position"),
    Measurement(
        quality_id="shape:mate_in_two", detector_id="CG-09-02",
        label_set="lichess:mateIn2", n=300, recall=1.0,
        control_label_set="lichess puzzles carrying no mate theme",
        control_n=300, false_positive_rate=0.0,
        measured_on="2026-11-30",
        script="backend/scripts/prove_forced_mate.py",
        note="exhaustive search, 6.4 ms/position"),

    # --- named mate shapes: recall only, so all of these stay shadow ----
    Measurement(
        quality_id="shape:back_rank_mate", detector_id="CG-09-05",
        label_set="lichess:backRankMate", n=300, recall=1.0,
        control_label_set="real checkmates of a different named shape",
        control_n=250, false_positive_rate=0.0000,
        measured_on="2026-12-02",
        script="backend/scripts/detector_bench/named_mate_bench.py",
        note="CLEARS THE GATE: recall 100.0% on n=250, 0.0% false positives on 250 real checkmates of OTHER named shapes. The 2026-11-30 run measured recall only; this one reproduced it to within 0.7pp and adds the control, which was the missing half."),
    Measurement(
        quality_id="shape:smothered_mate", detector_id="CG-09-06",
        label_set="lichess:smotheredMate", n=300, recall=1.0,
        control_label_set="real checkmates of a different named shape",
        control_n=250, false_positive_rate=0.0000,
        measured_on="2026-12-02",
        script="backend/scripts/detector_bench/named_mate_bench.py",
        note="CLEARS THE GATE: recall 100.0% on n=250, 0.0% false positives on 250 real checkmates of OTHER named shapes. The 2026-11-30 run measured recall only; this one reproduced it to within 0.7pp and adds the control, which was the missing half."),
    Measurement(
        quality_id="shape:arabian_mate", detector_id="CG-09-08",
        label_set="lichess:arabianMate", n=300, recall=1.0,
        control_label_set="real checkmates of a different named shape",
        control_n=250, false_positive_rate=0.0000,
        measured_on="2026-12-02",
        script="backend/scripts/detector_bench/named_mate_bench.py",
        note="CLEARS THE GATE: recall 100.0% on n=250, 0.0% false positives on 250 real checkmates of OTHER named shapes. The 2026-11-30 run measured recall only; this one reproduced it to within 0.7pp and adds the control, which was the missing half."),
    Measurement(
        quality_id="shape:hook_mate", detector_id="CG-09-12",
        label_set="lichess:hookMate", n=300, recall=0.997,
        control_label_set="real checkmates of a different named shape",
        control_n=250, false_positive_rate=0.0000,
        measured_on="2026-12-02",
        script="backend/scripts/detector_bench/named_mate_bench.py",
        note="CLEARS THE GATE: recall 99.6% on n=250, 0.0% false positives on 250 real checkmates of OTHER named shapes. The 2026-11-30 run measured recall only; this one reproduced it to within 0.7pp and adds the control, which was the missing half."),
    Measurement(
        quality_id="shape:boden_mate", detector_id="CG-09-10",
        label_set="lichess:bodenMate", n=300, recall=0.91,
        control_label_set="real checkmates of a different named shape",
        control_n=250, false_positive_rate=0.0000,
        measured_on="2026-12-02",
        script="backend/scripts/detector_bench/named_mate_bench.py",
        note="Recall 90.4% on n=250 is below the 95% bar, so it stays shadow. The negative control is clean (0.0% on 250 real checkmates of other named shapes), so the gap is recall, not precision. The 2026-11-30 run measured recall only; this one reproduced it to within 0.7pp and adds the control, which was the missing half."),
    Measurement(
        quality_id="shape:dovetail_mate", detector_id="CG-09-13",
        label_set="lichess:dovetailMate", n=300, recall=0.903,
        control_label_set="real checkmates of a different named shape",
        control_n=250, false_positive_rate=0.0000,
        measured_on="2026-12-02",
        script="backend/scripts/detector_bench/named_mate_bench.py",
        note="Recall 90.4% on n=250 is below the 95% bar, so it stays shadow. The negative control is clean (0.0% on 250 real checkmates of other named shapes), so the gap is recall, not precision. The 2026-11-30 run measured recall only; this one reproduced it to within 0.7pp and adds the control, which was the missing half."),
    Measurement(
        quality_id="shape:double_bishop_mate", detector_id="CG-09-18",
        label_set="lichess:doubleBishopMate", n=300, recall=0.887,
        control_label_set="real checkmates of a different named shape",
        control_n=250, false_positive_rate=0.0000,
        measured_on="2026-12-02",
        script="backend/scripts/detector_bench/named_mate_bench.py",
        note="Recall 88.8% on n=250 is below the 95% bar, so it stays shadow. The negative control is clean (0.0% on 250 real checkmates of other named shapes), so the gap is recall, not precision. The 2026-11-30 run measured recall only; this one reproduced it to within 0.7pp and adds the control, which was the missing half."),
    Measurement(
        quality_id="shape:anastasia_mate", detector_id="CG-09-09",
        label_set="lichess:anastasiaMate", n=300, recall=0.81,
        control_label_set="real checkmates of a different named shape",
        control_n=250, false_positive_rate=0.0000,
        measured_on="2026-12-02",
        script="backend/scripts/detector_bench/named_mate_bench.py",
        note="Recall 80.8% on n=250 is below the 95% bar, so it stays shadow. The negative control is clean (0.0% on 250 real checkmates of other named shapes), so the gap is recall, not precision. The 2026-11-30 run measured recall only; this one reproduced it to within 0.7pp and adds the control, which was the missing half."),
    Measurement(
        quality_id="shape:kill_box_mate", detector_id="CG-09-21",
        label_set="lichess:killBoxMate", n=300, recall=0.80,
        control_label_set="real checkmates of a different named shape",
        control_n=250, false_positive_rate=0.0000,
        measured_on="2026-12-02",
        script="backend/scripts/detector_bench/named_mate_bench.py",
        note="Recall 79.6% on n=250 is below the 95% bar, so it stays shadow. The negative control is clean (0.0% on 250 real checkmates of other named shapes), so the gap is recall, not precision. The 2026-11-30 run measured recall only; this one reproduced it to within 0.7pp and adds the control, which was the missing half."),
    # ------------------------------------------------------------------
    # 2026-12-01. Tactical motifs, measured against Lichess themes.
    #
    # RECALL ONLY for most of these: the solver's own move is moves[1]
    # and a theme can apply anywhere in the solution line, so a miss at
    # moves[1] is not proof of blindness and these are FLOORS. Where a
    # hard negative was run it is recorded, and nothing here is near the
    # 0.95 CAPTION bar, so every row stays shadow.
    #
    # The scripts are one-off measurement harnesses in the session
    # scratchpad rather than committed tooling; each row names the
    # method in its note so it can be re-run.
    # ------------------------------------------------------------------

    # --- the five fork rows, filtered by the piece that actually moved,
    # because Lichess has ONE `fork` theme for all five -------------
    Measurement(
        quality_id="shape:knight_fork", detector_id="CG-08-01",
        label_set="lichess:fork (solution moves a knight)", n=400,
        recall=0.908, measured_on="2026-12-01",
        note="through the detector bus, shapes read from the board "
             "before the move as production reads them"),
    Measurement(
        quality_id="shape:pawn_fork", detector_id="CG-08-02",
        label_set="lichess:fork (solution moves a pawn)", n=319,
        recall=0.398, measured_on="2026-12-01",
        note="lowest of the five fork rows"),
    Measurement(
        quality_id="shape:queen_fork", detector_id="CG-08-03",
        label_set="lichess:fork (solution moves the queen)", n=400,
        recall=0.958, measured_on="2026-12-01",
        note="highest recall of the five; no negative control yet, so "
             "it cannot be promoted on this alone"),
    Measurement(
        quality_id="shape:bishop_fork", detector_id="CG-08-04",
        label_set="lichess:fork (solution moves a bishop)", n=400,
        recall=0.762, measured_on="2026-12-01"),
    Measurement(
        quality_id="shape:rook_fork", detector_id="CG-08-05",
        label_set="lichess:fork (solution moves a rook)", n=400,
        recall=0.698, measured_on="2026-12-01"),

    # --- pin and skewer: TWO implementations exist and they win
    # opposite rows, which is why each row is measured, not the family
    Measurement(
        quality_id="shape:pin", detector_id="CG-08-07",
        label_set="lichess:pin", n=400, recall=0.510,
        measured_on="2026-12-01",
        note="the static census BEATS the created-alignment prover here "
             "(51.0% against 24.8%): a pin puzzle is usually about "
             "exploiting a pin that already stands, so this row keeps "
             "shape_detectors"),
    Measurement(
        quality_id="alignment:skewer", detector_id="CG-08-09",
        label_set="lichess:skewer", n=400, recall=0.648,
        measured_on="2026-12-01",
        note="the row was RE-POINTED today. detect_skewer raised a shape "
             "on 7.5% and named the played move on 0.0%; "
             "verify_created_alignment proves 64.8% and takes the move as "
             "an argument, so it is attributed by construction"),
    Measurement(
        quality_id="motif:relative_pin", detector_id="CG-08-08",
        label_set="none: Lichess has no relativePin theme", n=0,
        measured_on="2026-12-01",
        note="NOT VALIDATED against outside labels -- the `pin` theme is "
             "mostly absolute pins, which this row excludes by name. "
             "Fires on 1.746% of 13,058 real decisions, and 45.6% of "
             "those have a rear piece that walks off the ray for free "
             "(reported per ray as rear_can_dissolve_it)"),

    # --- the rest of the already-wired rows -------------------------
    Measurement(
        quality_id="shape:hidden_attack", detector_id="CG-08-10",
        label_set="lichess:discoveredAttack", n=400, recall=0.795,
        measured_on="2026-12-01"),
    Measurement(
        quality_id="shape:remove_the_guard", detector_id="CG-08-18",
        label_set="lichess:capturingDefender", n=400, recall=0.372,
        measured_on="2026-12-01",
        note="a static census that names the played move on 0% of "
             "labelled positions; the same defect the skewer row had"),
    Measurement(
        quality_id="shape:clearance_for_attack", detector_id="CG-08-21",
        label_set="lichess:clearance", n=400, recall=0.190,
        control_label_set="lichess:sacrifice, not labelled clearance",
        control_n=400, false_positive_rate=0.140,
        measured_on="2026-12-01",
        note="was 1.5% until today: the detector pops the board to see "
             "which line opened, and production built the context from a "
             "FEN with an empty move stack, so it could never fire. It "
             "reads ctx.after_board now. The control is high -- it cannot "
             "separate a clearance from a sacrifice in general -- and it "
             "fires on 1.26% of 13,058 real decisions"),
    Measurement(
        quality_id="shape:no_safe_square", detector_id="CG-08-24",
        label_set="lichess:trappedPiece", n=400, recall=0.005,
        measured_on="2026-12-01",
        note="ORPHANED. This measured detect_no_safe_square, which no "
             "catalogue row reads any more: 0.5% recall, and it named "
             "the played move on 0.0% of 250 labelled positions. Kept "
             "so the comparison that moved the row stays auditable"),
    Measurement(
        quality_id="motif:trapped_piece", detector_id="CG-08-24",
        label_set="lichess:trappedPiece", n=250, recall=0.572,
        control_label_set="lichess:mateIn2, not labelled trappedPiece",
        control_n=250, false_positive_rate=0.0,
        measured_on="2026-12-01",
        note="THE REPLACEMENT, measured through the bus on contexts "
             "built from a FEN as production builds them. 57.2% against "
             "the census's 0.5%. The negative control is the confound "
             "that killed three earlier readings: in a mating attack "
             "every enemy move loses material, so 'every move of this "
             "piece loses' fired on 31.6% of mateIn2 and 30.26% of all "
             "13,058 real decisions. Excluding mate scores and "
             "requiring the piece to be attacked gives 0.0% there and "
             "3.38% on real play -- 16.9x enrichment. A second control, "
             "lichess:hangingPiece not labelled trapped, is 5.6%, which "
             "is legitimate overlap: a hanging piece with nowhere to go "
             "IS trapped"),
    Measurement(
        quality_id="shape:free_piece", detector_id="CG-08-25",
        label_set="lichess:hangingPiece", n=400, recall=1.0,
        measured_on="2026-12-01",
        note="400 of 400. NO negative control, so it stays shadow: a "
             "detector that answers yes everywhere also scores 100%"),
    Measurement(
        quality_id="shape:back_rank_trap", detector_id="CG-08-35",
        label_set="lichess:backRankMate", n=400, recall=0.612,
        measured_on="2026-12-01"),

    # --- the ten rows built today -----------------------------------
    Measurement(
        quality_id="motif:double_check", detector_id="CG-08-12",
        label_set="lichess:doubleCheck", n=300, recall=0.637,
        measured_on="2026-12-01",
        note="a floor: the theme can apply anywhere in the line, and this "
             "is measured at moves[1] only. Fires on 0.023% of 13,058 "
             "real decisions"),
    Measurement(
        quality_id="motif:xray", detector_id="CG-08-23",
        label_set="lichess:xRayAttack", n=300, recall=0.710,
        measured_on="2026-12-01",
        note="REBUILT today. The first definition recalled 4.7% while "
             "firing on 3.50% of arbitrary decisions -- no discrimination "
             "-- so the mechanism was read off twelve labelled positions: "
             "support THROUGH the enemy piece that will recapture. Now "
             "0.023% of real decisions"),
    Measurement(
        quality_id="motif:underpromotion", detector_id="CG-08-26",
        label_set="lichess:underPromotion", n=300, recall=0.323,
        measured_on="2026-12-01",
        note="limited by the three-ply horizon: most underpromotions pay "
             "off later in the line. 0 of 13,058 real decisions"),
    Measurement(
        quality_id="motif:interference", detector_id="CG-08-19",
        label_set="lichess:interference", n=300, recall=0.193,
        measured_on="2026-12-01",
        note="plus 10.0% abstentions where the payoff lies past the "
             "three-ply horizon. 0.230% of 13,058 real decisions"),
    Measurement(
        quality_id="motif:king_fork", detector_id="CG-08-06",
        label_set="lichess:fork (solution moves the king)", n=77,
        recall=0.013, measured_on="2026-12-01",
        note="1 fire in the 77 king-move solutions among 25,000 labelled "
             "forks, and 0 of 13,058 real decisions. The motif is that "
             "rare: two hand-built positives were correctly refused "
             "because the defence held"),
    Measurement(
        quality_id="motif:discovered_check", detector_id="CG-08-11",
        label_set="none: discoveredAttack is CG-08-10's theme", n=0,
        measured_on="2026-12-01",
        note="NOT VALIDATED against outside labels -- Lichess has no "
             "discoveredCheck theme and most discoveredAttack puzzles are "
             "not checks. 4 fires on 13,058 real decisions, each read and "
             "verified by hand"),
    Measurement(
        quality_id="motif:desperado", detector_id="CG-08-22",
        label_set="none: Lichess has no desperado theme", n=0,
        measured_on="2026-12-01",
        note="NOT VALIDATED against outside labels. 0.207% of 13,058 real "
             "decisions"),
    Measurement(
        quality_id="motif:battery", detector_id="CG-08-30",
        label_set="none: Lichess has no battery theme", n=0,
        measured_on="2026-12-01",
        note="NOT VALIDATED against outside labels. 0.682% of 13,058 real "
             "decisions, plus 17 abstentions"),
    Measurement(
        quality_id="motif:cross_pin", detector_id="CG-08-33",
        label_set="none: Lichess has no crossPin theme", n=0,
        measured_on="2026-12-01",
        note="NOT VALIDATED against outside labels. 0.107% of 13,058 real "
             "decisions, plus 23 abstentions"),

    # --- the first two Active Diagnostic rows, 2026-12-02 --------------
    #
    # CG-05-02's label set is used BACKWARDS, and that is the point. A
    # `defensiveMove` puzzle's moves[1] is an engine-verified move that
    # HOLDS the position. The row claims "he failed to address a threat
    # he could have addressed", so on a verified correct defence it must
    # stay silent: every fire is a false accusation, counted on real
    # positions rather than ones I picked. 2.75% of 400.
    #
    # Sensitivity comes from the same positions with moves[1] swapped for
    # a random other legal move: 21.0%. Same boards, same threats, 7.6x
    # the fire rate -- so the row is reading the decision and not the
    # position, which is the failure that took CG-08-09 off its census.
    Measurement(
        quality_id="attention:threat_neglect", detector_id="CG-05-02",
        # REMEASURED 2026-12-02 after the rulings' threat rework. The
        # numbers below are SUPERSEDED; read this first.
        #
        #   promotion-race false accusations   11 -> 2   FIXED
        #   overall false accusation rate   2.75% -> 5.75%   REGRESSION
        #
        # Then checked all 23 remaining: ZERO were witness bugs. In every
        # one the engine-verified solution deliberately gives up the named
        # material for something better. So the row needs a candidate
        # evaluation, not a cleverer threat witness, and it now declares
        # the `multipv` need -- EXPENSIVE, so it is skipped with a reason
        # in the nightly deriver and runs only in the engine tier.
        # Production recall is zero until that tier runs it. Not promoted.
        label_set="lichess:defensiveMove, solution move (inverted use)",
        n=400, recall=None,
        control_label_set="lichess:defensiveMove, verified correct defence",
        control_n=400, false_positive_rate=0.0275,
        measured_on="2026-12-02",
        script="scratchpad/measure_attention_rows.py",
        note="SHADOW. The label set gives verified correct defences, so it "
             "measures false accusation (2.75%) and not recall. Firing on a "
             "random other legal move in the same 400 positions: 21.0%. "
             "Coverage ceiling is inherited: describe_threat names a threat "
             "on 61.9% of this theme, so a threat it cannot name is "
             "invisible to the row. Known miss, from the 11 false "
             "accusations: a promotion race answered by counter-promoting "
             "is sound counterplay the clause does not yet recognise."),
    Measurement(
        quality_id="attention:last_move_awareness", detector_id="CG-05-10",
        label_set="none: no outside label set marks 'failed to address what "
                  "the last move changed'",
        n=0,
        measured_on="2026-12-02",
        note="NOT VALIDATED against outside labels, by the row's own spec "
             "('independent validation lead: none'). Its falsifier is "
             "metamorphic instead and is enforced in "
             "tests/test_attention_threat_rows.py: with the threat graph "
             "unchanged across the opponent's move the row must stay "
             "silent while CG-05-02 still fires. A corpus rate needs the "
             "ordered previous row per decision and has not been run."),
    # ---------------------------------------------------------------
    # The cognitive slice, 2026-12-02. All three are EXERCISE-mode rows
    # and none has an outside label set -- each row's own spec says
    # "independent validation lead: none (no exact external theme for
    # construct)". So the falsifier the spec supplied IS the validation,
    # and it is metamorphic: it varies one thing and demands the verdict
    # move. Recorded with n=0 because no real person has answered a
    # probe yet. Shadow, and not promotable until somebody has.
    # ---------------------------------------------------------------
    # ---------------------------------------------------------------
    # CG-13-17, 2026-12-02. REGISTERED AND EFFECTIVELY SILENT. Recorded
    # in full because the failure is the useful part.
    # ---------------------------------------------------------------
    Measurement(
        quality_id="defence:move_recognised", detector_id="CG-13-17",
        label_set="lichess:defensiveMove, solution move (inverted use)",
        n=400,
        control_n=400,
        false_positive_rate=0.0,
        measured_on="2026-12-02",
        note="DID NOT CLEAR ITS CONTROL AS SPECIFIED, and stays shadow. "
             "Ungated it credited the verified defence 21.2% and a RANDOM "
             "other legal move 13.2% -- 1.6x, where CG-05-02 reaches 7.6x "
             "on the same witness. Gated at holding/legal < 0.10 (the only "
             "band with usable separation, 3.7x on n=52 of 900) it now "
             "fires on 3 of 400 defensiveMove positions, 0.8% recall, with "
             "0 of 400 false credits. Clean but near-silent, and far below "
             "the brief's 95% recall bar. THE ASYMMETRY IS THE FINDING: of "
             "900 eligible positions 466 (52%) have >=75% of legal moves "
             "answering the named threat, and there crediting the solution "
             "fires 99.4% versus 96.8% for a random move (1.0x). Missing "
             "what 82% of moves would have handled is strong evidence; "
             "doing what 82% of moves would have done is none. One witness "
             "supports the accusation and not the mirror credit. Also "
             "narrowed by the gate: every sub-0.10 position found was a "
             "pawn_about_to_promote threat, so as gated this is largely a "
             "promotion-defence row, not a general defence row."),
    Measurement(
        quality_id="probe:opponent_reply_awareness", detector_id="CG-15-06",
        label_set="none: no outside label set marks 'named the opponent's "
                  "strongest reply'",
        n=0,
        measured_on="2026-12-02",
        note="NOT VALIDATED against outside labels, by the row's own spec. "
             "Falsifier, enforced in tests/test_detector_cognitive.py: the "
             "row reads the submitted REPLY only and never the player's own "
             "move, so a correct move with a missed strongest reply earns "
             "robust-move credit only and never awareness. No real user has "
             "answered an opponent-reply probe, so there is no rate."),
    Measurement(
        quality_id="probe:candidate_omission", detector_id="CG-15-08",
        label_set="none: no outside label set marks 'omitted a required "
                  "candidate class'",
        n=0,
        measured_on="2026-12-02",
        note="NOT VALIDATED against outside labels, by the row's own spec. "
             "Falsifier, enforced in tests/test_detector_cognitive.py, both "
             "halves: a different move in the SAME equivalence class is not "
             "an omission, and a distinct only-saving class left out is. "
             "The denominator is required classes in authored tasks and "
             "never all legal moves -- using legal moves is the shape of "
             "the 87% fork-miss artifact. No real user has completed a "
             "candidate-generation probe, so there is no rate."),
    Measurement(
        quality_id="probe:confidence_calibration", detector_id="CG-24-02",
        label_set="none: no outside label set carries stated confidence",
        n=0,
        measured_on="2026-12-02",
        note="NOT VALIDATED against outside labels, by the row's own spec. "
             "Falsifier, enforced in tests/test_detector_cognitive.py and "
             "taken verbatim from the spec: holding correctness fixed and "
             "changing only the stated numbers, 80% claimed with 80% "
             "observed must score better than 90% claimed with 40%. A Brier "
             "score satisfies it; an accuracy figure cannot tell the two "
             "apart at all, since correctness is identical. Speed is never "
             "read as confidence. No real user has given a pre-feedback "
             "confidence, so there is no rate."),
    # ---------------------------------------------------------------
    # The two named mates that had NO prior measurement at all.
    # scripts/detector_bench/named_mate_bench.py, 2026-12-02.
    # ---------------------------------------------------------------
    Measurement(
        quality_id="shape:swallows_tail_mate", detector_id="CG-09-14",
        label_set="lichess:swallowstailMate", n=250, recall=1.0000,
        control_label_set="real checkmates of a different named shape",
        control_n=250, false_positive_rate=0.0000,
        measured_on="2026-12-02",
        script="backend/scripts/detector_bench/named_mate_bench.py",
        note="CLEARS THE GATE: recall 100.0%% on n=250, 0.0%% false "
             "positives on 250 real checkmates of OTHER named shapes. Never "
             "measured before today."),
    Measurement(
        quality_id="shape:epaulette_mate", detector_id="CG-09-11",
        label_set="lichess:epauletteMate", n=250, recall=0.0960,
        control_label_set="real checkmates of a different named shape",
        control_n=250, false_positive_rate=0.0000,
        measured_on="2026-12-02",
        script="backend/scripts/detector_bench/named_mate_bench.py",
        note="CLASSIFIER DEFECT, not a threshold problem. 9.6%% recall on "
             "n=250 means mate_patterns.classify_mate fails to recognise what "
             "Lichess calls an epaulette mate on nine tenths of its own "
             "examples. The negative control is clean (0.0%% on 250), so it "
             "is not over-firing -- it is barely firing. The definition "
             "needs fixing; the bar does not."),
]


def install() -> Dict[str, QualityGrade]:
    """Apply every measurement to the gate. Returns what each one earned."""
    out: Dict[str, QualityGrade] = {}
    for m in MEASUREMENTS:
        grade = grade_from_measurement(m)
        register_measured_authorization(m.quality_id, Authorization(
            grade=grade,
            evidence_ref=m.script or "backend/services/detector_evidence.py",
            rationale=_rationale(m),
            limitations=() if m.has_negative_control() else (
                "No negative control: the false-positive rate on positions "
                "the label set calls something else has not been measured.",
            ),
        ))
        out[m.quality_id] = grade
    return out
