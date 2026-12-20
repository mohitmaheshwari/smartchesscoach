"""
AS -- the assessment provider: evidence a played game cannot supply.

WHY THIS EXISTS
---------------
182 of the 308 waived catalogue rows carry an explicit dependency list,
and `AS` appears in 49 of them -- the third most-demanded provider after
candidate quality and board history. Those rows ask things a PGN cannot
answer, because the PGN records only the move that was played:

  * which candidates did he even consider (CG-15-08)
  * what did he expect the opponent to reply (CG-15-06)
  * how sure was he (CG-24-02)
  * does he prefer a passive move when a sound active one exists
    (CG-01-02 and the 42 other rows blocked on `move_activity_class`)

The last one is the important case. Nothing stored says whether a move
is active or passive, and the blunder-rate shorthand for it was MEASURED
FALSE on our corpus on 2026-11-30. A probe sidesteps the missing field
entirely: show a position holding one sound active option and one
inferior-but-safe option, and record which one he taps. The preference
is observed directly instead of inferred from a field we do not have.

WHAT THE MEASURED DATA SAYS ABOUT SHAPE
---------------------------------------
Measured against prod `diagnostic_sessions` on 2026-12-02: 49 sessions
from 33 distinct users between 2026-05-24 and 2026-11-22.

    22 of 49 sessions answered ZERO questions
    median questions answered per session: 1
    ran the full 20: 3

So a 20-item assessment does not collect 20 answers, it collects one.
Every probe here is therefore sized to pay off in ONE to THREE taps and
to yield usable evidence from a single answer, with abstention when the
evidence is thin rather than a confident claim from n=1. A bank of long
assessments would be authoring work spent on a run nobody finishes.

THE FOUR REFUSALS
-----------------
Mohit's standing rules and the pack's §1 both insist on these, so they
are enforced in code rather than described in a comment. Each one is a
raise or an explicit abstention, because a rule that lives only in a
docstring is a rule that gets broken by the next caller:

 1. Exercise evidence NEVER merges into a real-game measurement.
    `merge_with_game_evidence` exists only to raise. An assessment says
    what he CAN do; a game says what he DID. A row that silently swaps
    the first for the second is making a claim nobody measured.

 2. A single exercise cannot establish a persistent trait. Below
    `MIN_ATTEMPTS_FOR_TRAIT` the observation abstains WITH A REASON.

 3. An imposed timer cannot support a claim about voluntary haste. If he
    was rushed by us, his hurry is ours, not his. Any probe carrying
    `imposed_time_s` is barred from the impulsiveness claims outright.

 4. Confidence is evidence only when it was recorded BEFORE he saw
    whether he was right. Afterwards it measures memory, not calibration.

CONTROLS ARE NOT OPTIONAL
-------------------------
An observation drawn only from items that DO contain the pattern cannot
tell "he sees forks" from "he says fork to everything" -- the same
failure that took CG-08-09 off its census and that CG-05-02's 2.75%
false-accusation rate was built to rule out. So an observation requires
at least one answered control item whose correct response is "no, not
here". Without one it abstains.

Not a scope document: the build definitions are
docs/detector_programme/active_diagnostic_pack/308_ROW_BUILD_AND_DIAGNOSTIC_SPEC.md
"""

from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass, field, replace
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

logger = logging.getLogger(__name__)

__all__ = [
    "TASK_TYPES", "CONTROL_KINDS", "ProbeItem", "ProbeAttempt",
    "ProbeOutcome", "ProbeObservation", "grade_attempt",
    "observation_from_attempts", "merge_with_game_evidence",
    "omitted_classes", "calibration_from_attempts",
    "load_item_bank", "public_item",
    "EXERCISE_ONLY_CLAIMS", "CLAIMS_BARRED_UNDER_IMPOSED_TIME",
    "MIN_ATTEMPTS_FOR_TRAIT",
]

try:
    import chess as _chess
except Exception:                                    # pragma: no cover
    _chess = None                                    # type: ignore


# ---------------------------------------------------------------------
# The eight task types are the pack's §3.1, unchanged. Each one is a
# different QUESTION, not a different skin on the same puzzle, and the
# evidence each can carry differs -- which is why the task is stored on
# the attempt and checked at observation time.
# ---------------------------------------------------------------------
TASK_TYPES = {
    # Two taps, piece then destination. No list of candidate answers and
    # no motif clue: a cued board tells you he can apply a named motif,
    # not that he saw it was there.
    "board_move",
    # Commit the move FIRST, then pick the reason, then see correctness.
    # A right move with a wrong reason is different evidence from a right
    # move with the right reason, and the order is what keeps them apart.
    "move_and_reason",
    # Tap the threatened piece or square. "No real threat" and "unsure"
    # must both be offerable or the item leaks that a threat exists.
    "threat_id",
    # Real opportunity vs deceptive near-miss vs concept inappropriate.
    # This is the task type that produces the control items.
    "concept_discrimination",
    # Free board selection before any options are shown; count distinct
    # candidate classes. An omitted candidate CANNOT be inferred from a
    # PGN, which is the whole reason CG-15-08 was unbuildable.
    "candidate_generation",
    # He enters both sides. Playing on against a bot measures something
    # else: the bot's reply tells him what he failed to predict.
    "opponent_reply",
    # Start position plus moves in notation, board hidden.
    "visualization",
    # Tap the assessment and the reason, then execute several choices.
    "position_eval",
}

# What an item is FOR. The last three are controls: items where the
# correct answer is some form of "not here". An observation without one
# cannot separate skill from a standing yes.
CONTROL_KINDS = {
    "real",            # the pattern is genuinely present and winning
    "near_miss",       # looks like the pattern, refuted by one detail
    "no_opportunity",  # nothing of the kind is present
    "competing",       # present but a different priority is larger
}
_CONTROL_KINDS = {"near_miss", "no_opportunity", "competing"}

# Claims an exercise may support on its own. Anything else needs game
# evidence, and asking for it here returns an abstention.
EXERCISE_ONLY_CLAIMS = {
    "can_find_when_asked",      # demonstrated ability, cued or uncued
    "recognises_pattern",
    "generates_candidates",
    "predicts_opponent_reply",
    "calibrated_confidence",
    "prefers_active_option",    # the move_activity_class workaround
    # The three below are here deliberately, and only because of the bar
    # that follows. At FREE PACE, a fast wrong answer where a careful
    # right one was available is genuine evidence of voluntary haste --
    # that is the whole design of the pack's matched free/generous/
    # constrained triple. Under a clock WE imposed it is evidence about
    # our clock. Listing them as unsupportable instead would have been
    # tidier and wrong: it would make the bar below unreachable, which is
    # how it was first written here, and the refusal was dead code.
    "voluntary_haste",
    "impulsiveness",
    "chooses_not_to_check",
}

# Rule 3. An imposed clock makes poor play evidence about the clock.
CLAIMS_BARRED_UNDER_IMPOSED_TIME = {
    "voluntary_haste",
    "impulsiveness",
    "chooses_not_to_check",
}

# Rule 2. One answer is an anecdote. Four is not much, but it is the
# point where a 50% guesser and a 100% knower separate at all, and the
# measured median of 1 answer per session means a higher bar would
# abstain on every real user we have. Raise it when sessions get longer,
# never silently.
MIN_ATTEMPTS_FOR_TRAIT = 4
MIN_CONTROLS_FOR_TRAIT = 1


@dataclass(frozen=True)
class ProbeItem:
    """One question, with its truth attached and its purpose declared."""

    item_id: str
    row_ids: Tuple[str, ...]          # catalogue rows this item serves
    task: str                         # one of TASK_TYPES
    fen: str
    control_kind: str = "real"        # one of CONTROL_KINDS
    # EVERY independently verified acceptable answer, not just the one
    # the generator happened to pick. A sound equivalent alternative
    # marked wrong teaches him we are broken, and poisons the numerator.
    accept: Tuple[str, ...] = ()
    # Where that truth came from. An item with no stated source cannot
    # be graded: see the raise in grade_attempt.
    truth_source: str = ""
    max_taps: int = 2
    # None means he set his own pace. A number means WE imposed it, and
    # that fact travels with every attempt on this item (rule 3).
    imposed_time_s: Optional[float] = None
    # For concept_discrimination and threat_id the right answer may be
    # "nothing here"; then `accept` is empty and this must be True, so an
    # empty accept-list is never confused with an unauthored item.
    answer_is_none: bool = False
    # candidate_generation only. The CLASSES he was required to find, by
    # mechanism, not the moves: the spec's denominator is "required
    # candidate classes", explicitly "not all legal moves". Two moves in
    # one class count once, which is what stops "omitted an equivalent
    # redundant option" from reading as a miss.
    # What he is asked, verbatim. Deliberately NOT secret and
    # deliberately flat: "Your move." A prompt that says "you are under
    # attack" turns an awareness probe into a defence probe, so the
    # wording is part of the item's truth and travels with it.
    prompt: str = ""
    required_classes: Tuple[str, ...] = ()
    # Which class each acceptable move belongs to, so a submitted move
    # can be credited to its class rather than matched literally.
    class_of_move: Mapping[str, str] = field(default_factory=dict)
    note: str = ""
    # The move the QUESTION IS ABOUT, in uci, so the board can draw it.
    # NEVER the move being asked for.
    #
    # Only the opponent_reply task has one. Its prompt already names the
    # move in words -- "You played Rgxf4. What is the opponent's
    # strongest reply?" -- and until 2026-12-02 the board showed the
    # position after that move with no sign of which move it was, so the
    # reader had to find a rook on f4 by reading SAN. Drawing it adds no
    # information the prompt did not already give; it just stops the
    # question costing a puzzle of its own to understand.
    #
    # board_move has none on purpose. The only move to draw there would
    # be the opponent's setup move, and on a Lichess puzzle the setup
    # move is almost always the one that creates the threat, so drawing
    # it would turn "did you notice" into "can you answer when told".
    # That is the one substitution the pack forbids.
    context_move: str = ""
    # Never served again, because it can teach nothing (one legal move, or
    # every move equal). Kept in the bank so an old answer still resolves.
    retired: bool = False
    # The Lichess rating of the puzzle it was built from; None when unrated.
    # Serving only: never shown, never part of the grade.
    rating: Optional[int] = None

    def is_control(self) -> bool:
        return self.control_kind in _CONTROL_KINDS

    def position_key(self) -> str:
        """What position this item was built from.

        Two items from the same Lichess puzzle must never reach the same
        person: all 40 real opponent_reply items were built from the same
        40 puzzles as the 40 board_move items, and each one's prompt
        states the other's answer in SAN. Serving both measures the
        second one's recall against a person who has been told.
        """
        src = self.truth_source or ""
        if "lichess_puzzles/" in src:
            tail = src.split("lichess_puzzles/", 1)[1]
            return "lichess_puzzles/" + tail.split()[0].rstrip(":,")
        return "item/" + self.item_id


@dataclass(frozen=True)
class ProbeAttempt:
    """What he actually did. Contaminants are recorded, never dropped."""

    item_id: str
    user_id: str
    answer: Optional[str] = None       # uci/san, a square, or a token
    # candidate_generation only: everything he put forward, in his own
    # order. Empty with `done=True` means he said he had none left.
    answers: Tuple[str, ...] = ()
    done: bool = False
    answered_none: bool = False        # he said "nothing here"
    skipped: bool = False
    unsure: bool = False
    elapsed_s: Optional[float] = None
    hint_shown: bool = False
    retry_index: int = 0
    # Rule 4: the number is worthless unless this is True.
    confidence: Optional[float] = None
    confidence_before_feedback: bool = False

    def is_clean(self) -> bool:
        """A clean attempt is his first, unaided answer.

        Hints and retries are kept because an abandoned run is itself
        data, but they cannot enter a numerator: a solve after a hint
        measures the hint.
        """
        return (not self.hint_shown) and self.retry_index == 0 \
            and not self.skipped


@dataclass(frozen=True)
class ProbeOutcome:
    verdict: str                      # correct|incorrect|skipped|ungradable
    item_id: str
    counts_toward_numerator: bool
    reason: str = ""


@dataclass(frozen=True)
class ProbeObservation:
    """An observation from exercises, permanently labelled as such."""

    row_id: str
    claim: str
    # Not a parameter. There is no code path that sets this to "GAME",
    # because an exercise result that calls itself game evidence is the
    # single failure mode Mohit named when he set this direction.
    evidence_mode: str = field(default="EXERCISE", init=False)
    supported: Optional[bool] = None  # None == abstained
    n_clean: int = 0
    n_controls: int = 0
    correct: int = 0
    false_positives: int = 0          # fired on a control item
    abstain_reason: str = ""
    may_claim_real_behaviour: bool = field(default=False, init=False)

    def as_payload(self) -> Dict[str, Any]:
        return {
            "row_id": self.row_id,
            "claim": self.claim,
            "evidence_mode": self.evidence_mode,
            "supported": self.supported,
            "n_clean": self.n_clean,
            "n_controls": self.n_controls,
            "correct": self.correct,
            "false_positives": self.false_positives,
            "abstain_reason": self.abstain_reason,
            "may_claim_real_behaviour": False,
            # The denominator travels with the number. Without it an
            # aggregator downstream can widen "4 eligible probes" into
            # "every decision he has ever made", which is exactly how
            # the 87% fork-miss artifact happened.
            "eligible_denominator": "answered_clean_probe_items",
        }


def _move_matches(fen: str, answer: str, accept: Sequence[str]) -> bool:
    """True when `answer` is any accepted move, read through the board.

    String comparison is not enough: the UI sends UCI, items are often
    authored in SAN, and 'Nxd5' and 'c3d5' are the same move. Compare
    parsed moves, or a legal answer gets marked wrong for its spelling.
    """
    if _chess is None or not accept:
        return False
    try:
        board = _chess.Board(fen)
    except Exception:
        return False

    def _parse(text: str):
        for fn in (board.parse_san, lambda t: _chess.Move.from_uci(t)):
            try:
                mv = fn(text)
            except Exception:
                continue
            if mv in board.legal_moves:
                return mv
        return None

    got = _parse(answer)
    if got is None:
        return False
    return any(_parse(a) == got for a in accept)


def grade_attempt(item: ProbeItem, attempt: ProbeAttempt) -> ProbeOutcome:
    """Grade one answer against the item's own stated truth.

    Never consults an engine. An item whose truth was not settled before
    it was served cannot be graded here at all -- grading at serve time
    is how a position gets scored against a search that happened to run
    shallow, and the verdict then depends on machine load.
    """
    if item.task not in TASK_TYPES:
        raise ValueError("unknown task type: %r" % (item.task,))
    if item.control_kind not in CONTROL_KINDS:
        raise ValueError("unknown control kind: %r" % (item.control_kind,))
    if not item.truth_source:
        raise ValueError(
            "item %s has no truth_source; an ungrounded item cannot be "
            "graded and must not be served" % item.item_id)
    if not item.accept and not item.answer_is_none:
        raise ValueError(
            "item %s accepts nothing and is not a 'nothing here' item; "
            "an empty accept list is an unauthored item, not a trick"
            % item.item_id)
    if attempt.item_id != item.item_id:
        raise ValueError("attempt is for %r, item is %r"
                         % (attempt.item_id, item.item_id))

    counts = attempt.is_clean()

    if attempt.skipped:
        return ProbeOutcome("skipped", item.item_id, False, "he skipped it")
    if attempt.unsure:
        # "Unsure" is an honest answer and NOT a wrong one. Scoring it
        # wrong would teach him to guess, and a guess is noise we would
        # then have to model. It leaves the numerator and denominator.
        return ProbeOutcome("skipped", item.item_id, False,
                            "he said unsure, which is not a wrong answer")

    if item.answer_is_none:
        ok = bool(attempt.answered_none)
    elif attempt.answered_none:
        ok = False                      # said nothing here; something was
    elif attempt.answer is None:
        return ProbeOutcome("ungradable", item.item_id, False,
                            "no answer recorded")
    elif item.task in ("board_move", "opponent_reply", "move_and_reason"):
        ok = _move_matches(item.fen, attempt.answer, item.accept)
    else:
        ok = attempt.answer.strip().lower() in {
            a.strip().lower() for a in item.accept}

    reason = "" if counts else (
        "hint shown" if attempt.hint_shown else
        "retry %d" % attempt.retry_index if attempt.retry_index else "")
    return ProbeOutcome("correct" if ok else "incorrect",
                        item.item_id, counts, reason)


def observation_from_attempts(
    row_id: str,
    claim: str,
    items: Mapping[str, ProbeItem],
    attempts: Sequence[ProbeAttempt],
) -> ProbeObservation:
    """Turn a person's answers into one observation, or abstain aloud.

    Returns an observation with `supported=None` and a reason whenever
    the evidence cannot carry the claim. An abstention is a result here,
    not an absence: a row that quietly returns nothing makes every
    player look like they passed.
    """
    if claim not in EXERCISE_ONLY_CLAIMS:
        return ProbeObservation(
            row_id=row_id, claim=claim,
            abstain_reason=(
                "%r is not a claim an exercise can support on its own; "
                "it needs game evidence" % claim))

    outcomes: List[Tuple[ProbeItem, ProbeAttempt, ProbeOutcome]] = []
    for a in attempts:
        item = items.get(a.item_id)
        if item is None:
            continue
        if row_id not in item.row_ids:
            continue
        outcomes.append((item, a, grade_attempt(item, a)))

    # Rule 3, before any counting: if we imposed the clock on any item
    # feeding a haste claim, the claim is not ours to make.
    if claim in CLAIMS_BARRED_UNDER_IMPOSED_TIME:
        if any(i.imposed_time_s is not None for i, _, _ in outcomes):
            return ProbeObservation(
                row_id=row_id, claim=claim,
                abstain_reason=(
                    "we imposed the clock on at least one item, so poor "
                    "play here is evidence about our timer and not about "
                    "his patience"))

    # Rule 4.
    if claim == "calibrated_confidence":
        bad = [a for _, a, _ in outcomes
               if a.confidence is not None and not a.confidence_before_feedback]
        if bad or not any(a.confidence is not None for _, a, _ in outcomes):
            return ProbeObservation(
                row_id=row_id, claim=claim,
                abstain_reason=(
                    "confidence was not captured before feedback on every "
                    "item, so it measures memory of the verdict rather "
                    "than calibration"))

    scored = [(i, a, o) for i, a, o in outcomes if o.counts_toward_numerator]
    reals = [t for t in scored if not t[0].is_control()]
    controls = [t for t in scored if t[0].is_control()]

    n_clean = len(scored)
    n_controls = len(controls)
    correct = sum(1 for _, _, o in reals if o.verdict == "correct")
    # On a control the right answer is "not here", so a WRONG answer is
    # the false positive: he claimed the pattern where there was none.
    false_positives = sum(1 for _, _, o in controls if o.verdict == "incorrect")

    if n_clean < MIN_ATTEMPTS_FOR_TRAIT:
        return ProbeObservation(
            row_id=row_id, claim=claim, n_clean=n_clean,
            n_controls=n_controls, correct=correct,
            false_positives=false_positives,
            abstain_reason=(
                "%d clean answers, need %d; one exercise cannot establish "
                "a persistent trait" % (n_clean, MIN_ATTEMPTS_FOR_TRAIT)))

    if n_controls < MIN_CONTROLS_FOR_TRAIT:
        return ProbeObservation(
            row_id=row_id, claim=claim, n_clean=n_clean,
            n_controls=n_controls, correct=correct,
            false_positives=false_positives,
            abstain_reason=(
                "no control item answered, so this cannot tell seeing the "
                "pattern from always claiming it"))

    if not reals:
        return ProbeObservation(
            row_id=row_id, claim=claim, n_clean=n_clean,
            n_controls=n_controls, correct=correct,
            false_positives=false_positives,
            abstain_reason="only control items answered; nothing to measure")

    # Supported means he got the real items right AND did not claim the
    # pattern on the controls. Both halves, because either alone is a
    # number that a standing yes would also produce.
    supported = (correct == len(reals)) and false_positives == 0
    return ProbeObservation(
        row_id=row_id, claim=claim, supported=supported,
        n_clean=n_clean, n_controls=n_controls, correct=correct,
        false_positives=false_positives)


def omitted_classes(item: ProbeItem,
                    attempt: ProbeAttempt) -> Optional[List[str]]:
    """Which required candidate CLASSES he did not put forward.

    None means the question cannot be asked of this attempt -- the item
    declares no required classes, or he never said he was done, so an
    empty list might just mean he was still thinking. That distinction
    is the whole guard the spec asks for: "Do not infer candidates not
    considered from PGN" has a sibling, which is do not infer them from
    an unfinished task either.

    A move is credited to its class, so submitting a different move in
    the same equivalence class is NOT an omission. That is the spec's
    own falsifier for CG-15-08.
    """
    if item.task != "candidate_generation" or not item.required_classes:
        return None
    if not attempt.done:
        return None

    found = set()
    for text in attempt.answers:
        cls = None
        # Direct spelling first, then through the board, so SAN and UCI
        # both land on the same class.
        for move_text, c in item.class_of_move.items():
            if move_text.strip().lower() == text.strip().lower():
                cls = c
                break
            if _move_matches(item.fen, text, (move_text,)):
                cls = c
                break
        if cls:
            found.add(cls)
    return [c for c in item.required_classes if c not in found]


def calibration_from_attempts(
    items: Mapping[str, ProbeItem],
    attempts: Sequence[ProbeAttempt],
    row_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Brier score and a signed gap per confidence bin.

    Only FIRST attempts with a pre-feedback number count, which is the
    spec's exclusion list made executable: speed is not confidence, one
    response is not a calibration, and a rating given after the verdict
    is memory.

    Returns `{"n": 0}` when nothing qualifies rather than a Brier of 0,
    because a Brier of 0 is a perfect score and would read as flawless
    calibration on no data at all.
    """
    rows: List[Tuple[float, int]] = []
    for a in attempts:
        item = items.get(a.item_id)
        if item is None:
            continue
        if row_id is not None and row_id not in item.row_ids:
            continue
        if a.confidence is None or not a.confidence_before_feedback:
            continue
        if not a.is_clean():
            continue
        out = grade_attempt(item, a)
        if out.verdict not in ("correct", "incorrect"):
            continue
        p = max(0.0, min(1.0, float(a.confidence)))
        rows.append((p, 1 if out.verdict == "correct" else 0))

    if not rows:
        return {"n": 0, "brier": None, "bins": {},
                "reason": "no clean first attempt carried a pre-feedback "
                          "confidence"}

    brier = sum((p - y) ** 2 for p, y in rows) / len(rows)
    bins: Dict[str, Dict[str, Any]] = {}
    for lo in (0.0, 0.2, 0.4, 0.6, 0.8):
        hi = lo + 0.2
        # The top bin takes 1.0 so a stated certainty is not discarded.
        sel = [(p, y) for p, y in rows
               if (lo <= p < hi) or (hi >= 1.0 and p == 1.0)]
        if not sel:
            continue
        stated = sum(p for p, _ in sel) / len(sel)
        observed = sum(y for _, y in sel) / len(sel)
        bins["%.1f-%.1f" % (lo, hi)] = {
            "n": len(sel),
            "stated": round(stated, 3),
            "observed": round(observed, 3),
            # Positive means overconfident: he claimed more than he got.
            "gap": round(stated - observed, 3),
        }
    return {"n": len(rows), "brier": round(brier, 4), "bins": bins}


_ITEM_BANK_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "data", "probe_items.json")

# Fields that must NEVER reach the client before the answer is in. The
# `note` is on this list and that is not fussiness: a control item's note
# literally says "control", which tells him the answer is no.
_SECRET_ITEM_FIELDS = ("accept", "truth_source", "answer_is_none",
                       "control_kind", "class_of_move", "note")


def load_item_bank(path: Optional[str] = None) -> Dict[str, ProbeItem]:
    """Read the generated item bank, dropping anything malformed.

    An item that cannot be turned into a ProbeItem is skipped and logged
    rather than served half-built: grade_attempt would raise on it at
    answer time, which would lose a real person's answer.
    """
    target = path or _ITEM_BANK_PATH
    try:
        with open(target, "r", encoding="utf-8") as fh:
            raw = json.load(fh)
    except Exception as exc:
        logger.warning("[probe] no item bank at %s: %s", target, exc)
        return {}

    out: Dict[str, ProbeItem] = {}
    for row in raw.get("items") or []:
        try:
            item = ProbeItem(
                item_id=str(row["item_id"]),
                row_ids=tuple(row.get("row_ids") or ()),
                task=str(row["task"]),
                fen=str(row["fen"]),
                control_kind=str(row.get("control_kind") or "real"),
                accept=tuple(row.get("accept") or ()),
                truth_source=str(row.get("truth_source") or ""),
                max_taps=int(row.get("max_taps") or 2),
                imposed_time_s=row.get("imposed_time_s"),
                answer_is_none=bool(row.get("answer_is_none")),
                prompt=str(row.get("prompt") or ""),
                required_classes=tuple(row.get("required_classes") or ()),
                class_of_move=dict(row.get("class_of_move") or {}),
                note=str(row.get("note") or ""),
                context_move=str(row.get("context_move") or ""),
                rating=row["rating"] if isinstance(row.get("rating"), int) else None,
            )
        except Exception as exc:
            logger.warning("[probe] skipping malformed item %r: %s",
                           row.get("item_id"), exc)
            continue
        if item.task not in TASK_TYPES:
            logger.warning("[probe] skipping %s: unknown task %r",
                           item.item_id, item.task)
            continue
        if not item.truth_source:
            logger.warning("[probe] skipping %s: no truth_source",
                           item.item_id)
            continue
        if not item.accept and not item.answer_is_none:
            logger.warning("[probe] skipping %s: accepts nothing",
                           item.item_id)
            continue
        # A context arrow that points at an accepted answer is the answer
        # drawn on the board. Strip it and serve the item without one
        # rather than drop a valid item -- but say so loudly, because it
        # means the generator produced something it should not have.
        if item.context_move and item.context_move in item.accept:
            logger.error("[probe] %s: context_move %r is an ACCEPTED "
                         "ANSWER; serving with no arrow",
                         item.item_id, item.context_move)
            item = replace(item, context_move="")
        # "What will they play?": every reply judged as good as the best one
        # is right, not only the one the Lichess line happened to hold
        # (services/probe_judgement.py, scored offline).
        if item.task == "opponent_reply" and not item.answer_is_none:
            from services.probe_judgement import is_retired, right_moves
            good = right_moves(item.item_id, item.fen)
            item = replace(item, accept=tuple(good) or item.accept,
                           retired=is_retired(item.item_id, item.fen))
        out[item.item_id] = item
    return out


def public_item(item: ProbeItem) -> Dict[str, Any]:
    """The item as the client may see it, before an answer is given.

    Built by naming what goes OUT rather than deleting what must not, so
    a field added to ProbeItem later cannot leak by default.

    `side_to_move` is stated explicitly. The same omission on the
    existing diagnostic path made every card print "Black to move"
    regardless of the truth, and 53.5% of those positions were White's.
    """
    side = None
    if _chess is not None:
        try:
            side = "white" if _chess.Board(item.fen).turn else "black"
        except Exception:
            side = None
    return {
        "item_id": item.item_id,
        "task": item.task,
        "fen": item.fen,
        "side_to_move": side,
        "max_taps": item.max_taps,
        "imposed_time_s": item.imposed_time_s,
        "prompt": item.prompt,
        # The move the question is about, for the board to draw. Emitted
        # for ONE task, whose prompt already names it in SAN; every other
        # task sends "" and the board draws nothing. Gated on the task
        # here, not only on the field being set, so a context_move that
        # someone later puts on a board_move item still cannot ship.
        "context_move": (item.context_move
                         if item.task == "opponent_reply" else ""),
        # Offered on every item, so that offering it is not itself a clue.
        "may_answer_unsure": True,
        # opponent_reply too: its controls are positions where his move
        # was mate, and the true answer is "no reply". Not offered, they
        # could not be answered at all (S11, 17 Dec: 2 of 5 questions).
        "may_answer_none": item.task in ("threat_id",
                                         "concept_discrimination",
                                         "opponent_reply"),
        "asks_confidence": True,
    }


def merge_with_game_evidence(*_args: Any, **_kwargs: Any) -> None:
    """Refuse, always. This function exists to be found and to say no.

    Somebody will eventually want one number combining "he solved 8 of
    10 fork probes" with "he missed 63.8% of forks in his games". Those
    are different quantities: the first is what he can do when told to
    look, the second is what he does when nobody tells him. Averaging
    them produces a figure that answers no question, and it would let an
    assessment quietly overwrite a measured behaviour -- the one thing
    the 2026-12-01 direction explicitly forbids.

    Report them side by side instead. The gap between them IS the
    finding: ability without transfer is a different coaching problem
    from not having the ability.
    """
    raise NotImplementedError(
        "exercise evidence and game evidence are different quantities and "
        "must be reported side by side, never merged into one number")
