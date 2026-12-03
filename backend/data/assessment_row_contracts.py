"""Per-row contracts for the assessment-bound catalogue rows.

WHY THIS FILE EXISTS, stated plainly: a shared interface is
infrastructure, not detector completion. `services/micro_assessment.py`
gives all 37 assessment-bound rows ONE place to read evidence from.
That proves none of them is correct. Each row needs its own eligible
unit, eligibility predicate, observable, positive and negative outcome,
denominator, exclusions, abstention conditions, aggregation rule and
the claim it is permitted to make to a player. Those are here.

PROVENANCE OF THE ELIGIBLE UNITS -- read this before trusting them.
The 2026-12-03 review said to "use the eligible-unit decisions supplied
in this review". No per-row units were supplied in it. Rather than
invent them and attribute them to someone else, every `eligible_unit`
below is MY proposal, derived from the row's canonical FIRE and MUST NOT
FIRE wording in
docs/detector_programme/active_diagnostic_pack/308_ROW_BUILD_AND_DIAGNOSTIC_SPEC.md,
and every one carries `unit_status="proposed"` until Mohit confirms it.
A proposed unit is enough to write and test code against. It is not
enough to show a player a number, and `permitted_claim` says so.

THRESHOLDS ARE NOT CALIBRATED. The review asks for "concept-specific,
calibrated proficiency requirements". Calibration needs observations,
and as of 2026-12-03 prod holds ZERO assessment answers from an
ordinary player. So `min_observations` here is a deliberately
conservative floor, marked `threshold_status="provisional"`. Calling an
uncalibrated number calibrated is the exact failure this project has
already hit twice this week, so it is not done here.

THE SEVEN DIMENSIONS. Evidence is kept per dimension rather than as one
binary. A player can recognise a motif when prompted and fail to find
it unprompted; both facts are true and neither is "mastery".
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple


# ---------------------------------------------------------------------
# The seven evidenced dimensions
# ---------------------------------------------------------------------
class Dimension:
    """What kind of ability a piece of evidence speaks to.

    Separate because they genuinely come apart. Prompted recognition is
    the cheapest and least informative; real-game transfer is the
    dearest and the only one that speaks to what a player actually DOES.
    """

    PROMPTED_RECOGNITION = "prompted_recognition"
    INDEPENDENT_RECOGNITION = "independent_recognition"
    EXECUTION = "execution"
    REASONING_RECOGNITION = "reasoning_recognition"
    CONCEPT_DISCRIMINATION = "concept_discrimination"
    DELAYED_RETENTION = "delayed_retention"
    REAL_GAME_TRANSFER = "real_game_transfer"


ALL_DIMENSIONS: Tuple[str, ...] = (
    Dimension.PROMPTED_RECOGNITION,
    Dimension.INDEPENDENT_RECOGNITION,
    Dimension.EXECUTION,
    Dimension.REASONING_RECOGNITION,
    Dimension.CONCEPT_DISCRIMINATION,
    Dimension.DELAYED_RETENTION,
    Dimension.REAL_GAME_TRANSFER,
)


# ---------------------------------------------------------------------
# Evidence modes: what a position can and cannot establish
# ---------------------------------------------------------------------
class EvidenceMode:
    """Why this position was shown, which bounds what it proves.

    A position the player has already had explained to him can show he
    corrected it. It cannot show he would find the idea unaided in a
    position he has never seen. Conflating the two inflates every
    recognition row, so the mode travels with the evidence.
    """

    #: A position from his own game that he has already reviewed, with
    #: the concept named. Shows correction, never generalization.
    DIAGNOSTIC_REPLAY = "diagnostic_replay"
    #: A position he has not seen, concept not named. The only mode
    #: that evidences independent recognition.
    INDEPENDENT = "independent"
    #: An unfamiliar position equivalent in structure to a known
    #: weakness. The only mode that evidences generalization.
    TRANSFER = "transfer"


#: Which dimensions each mode is allowed to speak to. Anything else is
#: refused at read time rather than quietly averaged in.
MODE_SUPPORTS: Dict[str, Tuple[str, ...]] = {
    EvidenceMode.DIAGNOSTIC_REPLAY: (
        Dimension.PROMPTED_RECOGNITION,
        Dimension.REASONING_RECOGNITION,
    ),
    EvidenceMode.INDEPENDENT: (
        Dimension.INDEPENDENT_RECOGNITION,
        Dimension.EXECUTION,
        Dimension.REASONING_RECOGNITION,
        Dimension.CONCEPT_DISCRIMINATION,
        Dimension.DELAYED_RETENTION,
    ),
    EvidenceMode.TRANSFER: (
        Dimension.INDEPENDENT_RECOGNITION,
        Dimension.EXECUTION,
        Dimension.CONCEPT_DISCRIMINATION,
        Dimension.DELAYED_RETENTION,
        Dimension.REAL_GAME_TRANSFER,
    ),
}


def mode_supports(mode: str, dimension: str) -> bool:
    return dimension in MODE_SUPPORTS.get(mode, ())


# ---------------------------------------------------------------------
# The contract
# ---------------------------------------------------------------------
@dataclass(frozen=True)
class RowContract:
    detector_id: str
    name: str
    #: The unit one eligible opportunity IS. My proposal; see the
    #: module docstring.
    eligible_unit: str
    eligibility: str            # when a unit counts at all
    observable: str             # what is read, field by field
    positive: str               # what counts as the behaviour firing
    negative: str               # what counts as it NOT firing
    denominator: str            # what the numerator is divided by
    exclusions: Tuple[str, ...]
    abstain_when: Tuple[str, ...]
    aggregation: str
    permitted_claim: str        # what may be said to a player, if anything
    dimension: str              # which dimension this row evidences
    min_observations: int
    route: str = "assessment"
    unit_status: str = "proposed"
    threshold_status: str = "provisional"


def _c(**kw) -> RowContract:
    return RowContract(**kw)


#: One shared sentence, because it is true of every row here and
#: repeating it in each `permitted_claim` would let one copy drift.
_NO_NUMBER_YET = (
    "no number may be shown to a player while unit_status is proposed "
    "and threshold_status is provisional; the coach may act on the "
    "evidence internally"
)


CONTRACTS: Tuple[RowContract, ...] = (
    _c(detector_id="CG-23-03", name="Puzzle-solving speed",
       eligible_unit="one graded item answered on a first, unaided attempt, "
                     "with an active-time measurement attached",
       eligibility="item_offered then answer_submitted with "
                   "attempt_number == 1, hint_level == 0, revealed false, "
                   "and active_ms present",
       observable="answer_submitted.active_ms",
       positive="median active_ms materially above this player's own "
                "distribution for items of the same form and difficulty",
       negative="median at or below that distribution",
       denominator="first unaided answers carrying active_ms, NOT items "
                   "offered: an item never answered has no speed",
       exclusions=("answers with no active_ms", "assisted answers",
                   "retries", "sessions the player left and resumed, where "
                   "wall-clock is not active time"),
       abstain_when=("fewer than the minimum answers with active_ms",
                     "no same-form comparison set for this player"),
       aggregation="median per player per item form; never a mean, which "
                   "one interrupted answer distorts",
       permitted_claim="slower or faster than his own usual pace on this "
                       "kind of item; " + _NO_NUMBER_YET,
       dimension=Dimension.EXECUTION, min_observations=8),

    _c(detector_id="CG-23-04", name="Hint dependency",
       eligible_unit="one offered item on which a hint was available and "
                     "an unaided attempt was possible",
       eligibility="item_offered where the item carries at least one hint, "
                   "and the player reached the item",
       observable="hint_requested events and answer_submitted.hint_level",
       positive="hint requested before any unaided attempt, repeatedly "
                "across items",
       negative="an unaided attempt made first, whether right or wrong",
       denominator="offered items that HAD a hint available; an item with "
                   "no hint cannot evidence hint dependency",
       exclusions=("items with no hints", "items skipped before display",
                   "hints requested after a first unaided attempt, which "
                   "are study, not dependency"),
       abstain_when=("fewer than the minimum hinted-eligible items",),
       aggregation="rate across items, per player",
       permitted_claim="tends to ask for help before trying; " + _NO_NUMBER_YET,
       dimension=Dimension.INDEPENDENT_RECOGNITION, min_observations=6),

    _c(detector_id="CG-23-05", name="Solution dependency",
       eligible_unit="one offered item where an independent attempt was "
                     "genuinely feasible and a solution was reachable",
       eligibility="item_offered, the item has a reveal, and the player "
                   "had the opportunity to answer first",
       observable="item_revealed events and answer_submitted.revealed",
       positive="solution revealed before any unaided attempt, repeatedly",
       negative="attempted before revealing, or never revealed",
       denominator="offered items with a reachable solution; a lesson "
                   "walkthrough is not a failure to try",
       exclusions=("walkthrough or demonstration items",
                   "items with no valid solution",
                   "reveals after a first unaided attempt"),
       abstain_when=("fewer than the minimum reveal-eligible items",),
       aggregation="rate across items, per player",
       permitted_claim="tends to look at the answer before trying; "
                       + _NO_NUMBER_YET,
       dimension=Dimension.INDEPENDENT_RECOGNITION, min_observations=6),

    _c(detector_id="CG-23-06", name="Guessing pattern",
       eligible_unit="one first unaided attempt with an active-time "
                     "measurement on an item that needs calculation",
       eligibility="answer_submitted, attempt_number == 1, unaided, "
                   "active_ms present, item form MOVE or LINE",
       observable="answer_submitted.active_ms with result, and "
                  "confidence when captured",
       positive="wrong answers returned faster than this player's own "
                "correct answers on the same item form, repeatedly",
       negative="time spent comparable or greater on wrong answers",
       denominator="first unaided attempts with active_ms on calculating "
                   "items",
       exclusions=("one-tap items, where speed carries no information",
                   "answers with no active_ms"),
       abstain_when=("fewer than the minimum wrong answers with time",
                     "no correct-answer baseline for this player"),
       aggregation="compare the player's own wrong-answer times against "
                   "his own correct-answer times; never a cohort mean",
       permitted_claim="answers quickly and wrongly on this kind of item; "
                       + _NO_NUMBER_YET,
       dimension=Dimension.EXECUTION, min_observations=6),

    _c(detector_id="CG-23-07", name="Puzzle difficulty readiness",
       eligible_unit="one first unaided answer on an item carrying an "
                     "independently assigned difficulty",
       eligibility="answer_submitted, first unaided, and the item has a "
                   "difficulty label not derived from this player's result",
       observable="item difficulty against result",
       positive="unaided success rate holds at a difficulty band above "
                "the player's current one",
       negative="success rate falls away at that band",
       denominator="first unaided answers per difficulty band",
       exclusions=("items with no independent difficulty",
                   "difficulty inferred from the player's own error, "
                   "which is circular"),
       abstain_when=("no independent difficulty labels on the items",
                     "fewer than the minimum answers in the band"),
       aggregation="rate per difficulty band, per player",
       permitted_claim="ready or not ready for harder items of this kind; "
                       + _NO_NUMBER_YET,
       dimension=Dimension.EXECUTION, min_observations=10),

    _c(detector_id="CG-23-08", name="Motif mastery",
       eligible_unit="one first unaided answer on an item whose canonical "
                     "ids include the motif being claimed",
       eligibility="answer_submitted, first unaided, item tagged with the "
                   "motif, and the evidence mode supports the dimension",
       observable="per-motif unaided correct and incorrect counts, by "
                  "evidence mode and by day",
       positive="the motif's proficiency requirement is met across the "
                "required dimensions",
       negative="requirement not met, or met only in diagnostic replay",
       denominator="first unaided answers tagged with that motif",
       exclusions=("assisted answers", "retries",
                   "diagnostic replay counted toward independent "
                   "recognition", "the same item counted twice"),
       abstain_when=("fewer than the minimum unaided answers",
                     "all evidence from one day",
                     "all evidence from one evidence mode"),
       aggregation="per motif, per dimension, per day; a single answer "
                   "never grants a dimension",
       permitted_claim="which dimensions of the motif are evidenced and "
                       "which are not; never the bare word mastered; "
                       + _NO_NUMBER_YET,
       dimension=Dimension.INDEPENDENT_RECOGNITION, min_observations=4),

    _c(detector_id="CG-23-09", name="Knowledge retention",
       eligible_unit="one delayed re-ask of a concept previously answered "
                     "unaided and correctly, after the retention delay",
       eligibility="a later answer_submitted on an item whose "
                   "retention_of names an earlier correct unaided answer, "
                   "at least the retention delay afterwards",
       observable="the later result against the earlier one",
       positive="still correct, unaided, after the delay",
       negative="incorrect or assisted on the delayed re-ask",
       denominator="delayed re-asks that became due AND were offered; a "
                   "re-ask never offered is a delivery gap, not forgetting",
       exclusions=("re-asks inside the delay",
                   "the identical position where only recall of the "
                   "position is being tested",
                   "re-asks of items first answered with help"),
       abstain_when=("no delayed re-ask has been offered",
                     "fewer than the minimum delayed re-asks"),
       aggregation="rate per concept, per delay band",
       permitted_claim="held or lost after a delay; " + _NO_NUMBER_YET,
       dimension=Dimension.DELAYED_RETENTION, min_observations=3),

    _c(detector_id="CG-23-10", name="Forgetting rate",
       eligible_unit="one delayed re-ask at a KNOWN delay on a concept "
                     "previously answered unaided and correctly",
       eligibility="as CG-23-09, and the delay is recorded, with re-asks "
                   "at two or more distinct delay bands",
       observable="unaided correctness against elapsed delay",
       positive="correctness declines as the delay lengthens",
       negative="correctness holds across delay bands",
       denominator="delayed re-asks per delay band",
       exclusions=("a single delay band, which cannot show a rate",
                   "re-asks of the identical position"),
       abstain_when=("fewer than two distinct delay bands",
                     "fewer than the minimum re-asks per band"),
       aggregation="correctness per delay band, then the trend across "
                   "bands; a rate needs at least two points",
       permitted_claim="how quickly this concept fades for him; "
                       + _NO_NUMBER_YET,
       dimension=Dimension.DELAYED_RETENTION, min_observations=6),

    _c(detector_id="CG-23-11", name="Relearning speed",
       eligible_unit="one concept that was lost on a delayed re-ask and "
                     "then re-taught and re-asked",
       eligibility="a failed delayed re-ask, a subsequent teaching event, "
                   "and a later unaided answer on the same concept",
       observable="attempts and elapsed items between the failure and the "
                  "next unaided success",
       positive="recovery in fewer attempts than his own first learning "
                "took for comparable concepts",
       negative="recovery taking as long or longer",
       denominator="concepts that were lost and then re-taught",
       exclusions=("concepts never lost",
                   "concepts lost and never re-taught, which measure "
                   "delivery"),
       abstain_when=("no concept has been lost and re-taught",
                     "no first-learning baseline for this player"),
       aggregation="per concept, compared with the player's own first "
                   "learning",
       permitted_claim="picks this back up quickly or slowly; "
                       + _NO_NUMBER_YET,
       dimension=Dimension.DELAYED_RETENTION, min_observations=3),

    _c(detector_id="CG-23-12", name="Spaced repetition effectiveness",
       eligible_unit="one concept assigned to a defined practice schedule "
                     "with a matched comparison schedule and a delayed "
                     "novel assessment",
       eligibility="schedule assignment recorded BEFORE practice, matched "
                   "exposure, and a later assessment on unseen items",
       observable="delayed unaided correctness by schedule arm",
       positive="the spaced arm retains better on novel items at equal "
                "exposure",
       negative="no difference, or the massed arm equal or better",
       denominator="concepts with a recorded schedule assignment and a "
                   "delivered delayed assessment in both arms",
       exclusions=("immediate quiz improvement",
                   "the same items re-asked, which measures memorising "
                   "an item",
                   "observational association presented as a causal "
                   "effect"),
       abstain_when=("no schedule has ever been assigned",
                     "only one arm exists",
                     "exposure is not matched between arms"),
       aggregation="between-arm comparison with the uncertainty stated; "
                   "randomise where feasible",
       permitted_claim="nothing causal until arms are assigned in "
                       "advance; " + _NO_NUMBER_YET,
       dimension=Dimension.DELAYED_RETENTION, min_observations=20),

    _c(detector_id="CG-23-13", name="Training consistency",
       eligible_unit="one calendar day on which the player opened the app "
                     "at all",
       eligibility="an app-open or session day is known for this player",
       observable="days with at least one attempted item against days "
                  "present",
       positive="attempts on a high proportion of present days, sustained",
       negative="long gaps between attempts while present",
       denominator="days the player was PRESENT, not calendar days: a "
                   "holiday is not inconsistency",
       exclusions=("days with no app open",
                   "days where nothing was offered, which measure "
                   "delivery"),
       abstain_when=("no presence signal exists for this player",
                     "fewer than the minimum present days"),
       aggregation="proportion of present days with an attempt, over a "
                   "stated window",
       permitted_claim="practises steadily or in bursts; " + _NO_NUMBER_YET,
       dimension=Dimension.EXECUTION, min_observations=14),

    _c(detector_id="CG-23-14", name="Training adherence",
       eligible_unit="one item that the coach PRESCRIBED and that was "
                     "delivered to the player",
       eligibility="a prescription exists, names the item, and an "
                   "impression was recorded",
       observable="prescribed items offered against prescribed items "
                  "attempted",
       positive="prescribed work attempted at a high rate",
       negative="prescribed work consistently left untouched after being "
                "seen",
       denominator="prescribed items with a recorded IMPRESSION; a "
                   "prescription never shown cannot be disobeyed",
       exclusions=("prescriptions with no impression",
                   "self-chosen practice, which is not adherence",
                   "items withdrawn by the coach"),
       abstain_when=("no prescription has been delivered",
                     "no impression events exist"),
       aggregation="rate across prescribed items, per player",
       permitted_claim="does or does not do the work set; " + _NO_NUMBER_YET,
       dimension=Dimension.EXECUTION, min_observations=6),

    _c(detector_id="CG-23-15", name="Training avoidance",
       eligible_unit="one recorded impression of an offered item",
       eligibility="item_offered exists for this player",
       observable="impressions against starts and skips",
       positive="repeatedly seeing an offer and not starting it",
       negative="starting what is offered",
       denominator="recorded IMPRESSIONS. This row is why item_offered "
                   "had to exist: without it, never shown and shown and "
                   "declined are the same row",
       exclusions=("offers with no impression",
                   "sessions abandoned mid-item, which is abandonment "
                   "rather than avoidance"),
       abstain_when=("no impression events exist for this player",
                     "fewer than the minimum impressions"),
       aggregation="start rate per impression, per player",
       permitted_claim="avoids starting what is offered; " + _NO_NUMBER_YET,
       dimension=Dimension.EXECUTION, min_observations=8),

    _c(detector_id="CG-23-16", name="Challenge avoidance",
       eligible_unit="one impression where items of DIFFERENT difficulty "
                     "were available and the player could choose",
       eligibility="a choice between difficulties was presented and "
                   "recorded",
       observable="chosen difficulty against the difficulties offered",
       positive="systematically choosing below his evidenced level when "
                "harder was offered",
       negative="choosing at or above his level",
       denominator="impressions that offered a real difficulty choice",
       exclusions=("single-difficulty offers, where there is no choice",
                   "choices made with no evidenced level to compare to"),
       abstain_when=("no difficulty choice has ever been offered",
                     "no evidenced level for this player"),
       aggregation="rate of below-level choices, per player",
       permitted_claim="picks the easier option when given the choice; "
                       + _NO_NUMBER_YET,
       dimension=Dimension.EXECUTION, min_observations=6),

    _c(detector_id="CG-23-17", name="Difficulty tolerance",
       eligible_unit="one started item carrying an independent difficulty "
                     "label",
       eligibility="an item with independent difficulty was started",
       observable="abandonment and skip rate by item difficulty",
       positive="abandonment rising sharply with difficulty",
       negative="abandonment flat across difficulty",
       denominator="started items per difficulty band",
       exclusions=("items with no independent difficulty",
                   "abandonment caused by a technical failure",
                   "difficulty inferred from his own error"),
       abstain_when=("no independent difficulty labels",
                     "fewer than the minimum started items per band"),
       aggregation="abandonment rate per difficulty band",
       permitted_claim="gives up as items get harder; " + _NO_NUMBER_YET,
       dimension=Dimension.EXECUTION, min_observations=10),

    _c(detector_id="CG-23-18", name="Real-game skill transfer",
       eligible_unit="one post-assessment GAME position where the "
                     "assessed concept genuinely applied",
       eligibility="a concept evidenced unaided in assessment, then a "
                   "later game containing an eligible opportunity for it, "
                   "by the detector's own board denominator",
       observable="the detector's fire rate on eligible game "
                  "opportunities before and after the assessment",
       positive="the error rate on eligible opportunities falls after",
       negative="no change, or it rises",
       denominator="eligible opportunities IN GAMES, from the board, not "
                   "assessment items. An exercise cannot evidence "
                   "transfer to itself",
       exclusions=("games played before the assessment",
                   "positions with no eligible opportunity",
                   "games whose date cannot be ordered against the "
                   "assessment"),
       abstain_when=("no eligible game opportunity after the assessment",
                     "no before-period baseline",
                     "fewer than the minimum opportunities on either side"),
       aggregation="before-and-after rate on the board denominator, with "
                   "the uncertainty stated",
       permitted_claim="the behaviour changed in real games, or it did "
                       "not; " + _NO_NUMBER_YET,
       dimension=Dimension.REAL_GAME_TRANSFER, min_observations=20),

    _c(detector_id="CG-23-20", name="Coaching recommendation effectiveness",
       eligible_unit="one coaching recommendation that was DELIVERED and "
                     "whose intended outcome is independently measurable",
       eligibility="a recommendation was recorded with an intended "
                   "outcome, an impression exists, and the outcome has an "
                   "independent measure",
       observable="the intended outcome measure before and after the "
                  "recommendation",
       positive="the intended outcome improves more than for comparable "
                "players who did not receive it",
       negative="no difference, or worse",
       denominator="delivered recommendations with a measurable intended "
                   "outcome",
       exclusions=("recommendations with no impression",
                   "recommendations with no stated intended outcome",
                   "self-selected uptake presented as a causal effect"),
       abstain_when=("no recommendation carries an intended outcome",
                     "no comparison group exists"),
       aggregation="matched comparison, with the uncertainty stated",
       permitted_claim="nothing causal without a comparison group; "
                       + _NO_NUMBER_YET,
       dimension=Dimension.REAL_GAME_TRANSFER, min_observations=20),

    # --- CG-15-12, the one row whose unit WAS ruled on --------------
    # Unit status "confirmed" here and nowhere else: the 2026-12-03
    # ruling states this eligible unit in full, so it is not my
    # proposal. Thresholds stay provisional -- no player has answered a
    # visualization item yet.
    _c(detector_id="CG-15-12", name="Visualization",
       eligible_unit="one valid, novel, unassisted, independently graded "
                     "first-attempt visualization task",
       eligibility="the item defeats every per-item shortcut actor, the "
                   "player has not seen it or its solution before, the "
                   "resulting position was never shown, no hint or reveal "
                   "was taken, and the response is in the answer space the "
                   "question asked for",
       observable="the submitted board fact against the exact fact obtained "
                  "by replaying the legal sequence with python-chess",
       positive="correct reconstruction of the requested resulting board "
                "fact",
       negative="incorrect reconstruction on an otherwise valid and "
                "independently attempted task",
       denominator="eligible first-attempt ANSWERED tasks within the same "
                   "representation mode and sequence-length stratum; an "
                   "offered task never answered is not in it",
       exclusions=("items a shortcut actor can answer, which never required "
                   "reconstruction",
                   "a revealed resulting position",
                   "previous solution exposure, including a position from a "
                   "game he has already reviewed",
                   "assisted attempts, which are kept as separate learning "
                   "evidence rather than discarded",
                   "missing answers",
                   "a response outside the question's answer space, which is "
                   "unresolved task comprehension and not a failure to "
                   "visualize",
                   "ordinary PGN accuracy, from which visualization ability "
                   "must never be inferred"),
       abstain_when=("fewer than the minimum eligible answered tasks in a "
                     "stratum",
                     "every eligible task came from one representation mode",
                     "task comprehension is unresolved"),
       aggregation="rate per representation mode and sequence-length "
                   "stratum; mode A is the primary measurement and the "
                   "hidden-board and blindfold modes are kept separate "
                   "because they add memory and notation load",
       permitted_claim="whether he reconstructed these positions correctly, "
                       "and factual feedback on completed attempts; "
                       + _NO_NUMBER_YET,
       dimension=Dimension.INDEPENDENT_RECOGNITION, min_observations=6,
       unit_status="confirmed"),

    # --- not an assessment row at all -------------------------------
    _c(detector_id="CG-23-19", name="Training-to-rating relationship",
       eligible_unit="one player-month with both a known training volume "
                     "and a dated rating observation at each end",
       eligibility="the player has a dated rating series and a recorded "
                   "training volume covering the same months",
       observable="training volume per month against rating change over "
                  "the following months",
       positive="a relationship that survives on players it was not "
                "fitted to",
       negative="no relationship, or one that does not replicate",
       denominator="player-months with BOTH series present",
       exclusions=("players with no dated rating series",
                   "months with no training volume",
                   "a correlation presented as an effect of training"),
       abstain_when=("fewer than the minimum player-months",
                     "no held-out players to replicate on"),
       aggregation="across players, held out, with the uncertainty "
                   "stated",
       permitted_claim="nothing until it replicates on unseen players; "
                       + _NO_NUMBER_YET,
       dimension=Dimension.REAL_GAME_TRANSFER, min_observations=200,
       route="longitudinal"),

    _c(detector_id="CG-22-11", name="Potential improvement range",
       eligible_unit="one player with a dated rating series long enough "
                     "to measure an outcome against a prior prediction",
       eligibility="a prediction was recorded BEFORE the outcome window, "
                   "and the window has closed",
       observable="predicted range against realised rating change",
       positive="predictions are calibrated on players they were not "
                "fitted to",
       negative="predictions not calibrated, so the row stays silent",
       denominator="closed prediction windows on held-out players",
       exclusions=("any range not recorded before its window",
                   "a range derived by removing his errors "
                   "hypothetically",
                   "an invented number"),
       abstain_when=("no prediction has been recorded in advance",
                     "no closed window on a held-out player",
                     "always, by default"),
       aggregation="calibration across held-out players",
       permitted_claim="nothing. This row abstains by design until "
                       "calibrated, and the contract forbids a number; "
                       + _NO_NUMBER_YET,
       dimension=Dimension.REAL_GAME_TRANSFER, min_observations=200,
       route="longitudinal"),
)


BY_ID: Dict[str, RowContract] = {c.detector_id: c for c in CONTRACTS}

#: Rows whose evidence is the attempt itself, served by the assessment
#: engine. CG-23-19 is deliberately NOT here: its route is longitudinal.
PROCESS_ROW_IDS: Tuple[str, ...] = tuple(
    c.detector_id for c in CONTRACTS if c.route == "assessment")

LONGITUDINAL_ROW_IDS: Tuple[str, ...] = tuple(
    c.detector_id for c in CONTRACTS if c.route == "longitudinal")


def contract_for(detector_id: str) -> Optional[RowContract]:
    return BY_ID.get(detector_id)


def unconfirmed_units() -> List[str]:
    """Rows whose eligible unit is still my proposal, not a decision."""
    return [c.detector_id for c in CONTRACTS if c.unit_status != "confirmed"]
