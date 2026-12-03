"""One graded micro-assessment engine that 37 catalogue rows read from.

Why this exists, and why it is not a thirty-eighth surface.

`data/detector_requirements.py` names `AS` as the binding dependency for
37 rows. Verified in prod on 2026-12-03, the existing assessment was
never the problem: the flags were on
(`HOME_REPLAY_DIAGNOSTIC_ENABLED=true`, `BOARD_GEOMETRY_LEARNING=true`),
68 players were eligible, 12 of those loaded the home page after the
feature shipped -- and `users.feature_flags.home_replay_diagnostic
.enabled` was granted to exactly **2** accounts, one of them the
reviewer's. Eleven of twelve eligible players were never shown it. So
the engine did not fail; the delivery did.

The 37 rows split cleanly, and that split is the whole architecture:

  CONSTRUCT rows (20: CG-15-*, CG-16-*, CG-17-*) ask the player a chess
  question -- calculate this line, evaluate this position, name the
  plan. They read GRADED ANSWERS tagged with canonical ids.

  PROCESS rows (17: CG-23-*) ask nothing about chess. Speed, hint
  dependency, solution dependency, guessing, retention, forgetting,
  avoidance, transfer: every one of them reads the TELEMETRY OF THE
  ATTEMPT, whatever the question was.

One engine, two readers. `evidence_for()` below is the single interface;
no row grows its own.

DESIGN RULES, from Mohit 2026-12-03:

  * one to three items a session, never a twenty-item onboarding test.
    The surface this replaces asked for `limit: 20`;
  * choose by UNCERTAINTY about this player, preferring positions from
    his recent games or named weaknesses;
  * feedback after each completed item, and never before the answer and
    any confidence are captured -- otherwise the thing being measured
    has been contaminated by the measurement;
  * skipping and resuming are first-class, not failures;
  * do NOT force three taps when the construct genuinely needs a line.
    `ItemForm` carries that, so a visualization row can ask for a real
    sequence while a readiness row stays one tap;
  * no mastery from a single answer.

Nothing here invents evidence. Every reader abstains with a stated
reason when the evidence underneath is too thin, because a row that
cannot answer has to be able to say why.

Storage reuses `learning_sessions` and the event vocabulary that
`board_geometry_service` already proved out -- `answer_submitted`
carrying stage, attempt number, hint level, revealed,
`evidence_eligible` and `rejection_reason`. Two events are added that
nothing recorded before: `item_offered`, so an impression can be told
from a refusal, and `item_skipped`.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

LESSON_TYPE = "micro_assessment"
SCHEMA_VERSION = 1

#: One to three. The twenty-item shape is the thing being replaced.
MIN_ITEMS_PER_SESSION = 1
MAX_ITEMS_PER_SESSION = 3

#: A single correct answer is an anecdote. Two independent ones, on
#: different days, are the floor before any row claims a player HAS a
#: skill -- and retention rows need a later session on top of that.
MIN_ANSWERS_FOR_A_CLAIM = 2
MIN_DISTINCT_DAYS_FOR_A_CLAIM = 2

#: Earliest a retention item may be re-asked.
RETENTION_DELAY = timedelta(hours=20)


# ---------------------------------------------------------------------
# What an item has to carry before it may be asked
# ---------------------------------------------------------------------
class ItemForm:
    """How the player answers. Not every construct fits three taps."""

    ONE_TAP = "one_tap"            # pick a square or a move
    MOVE = "move"                  # play one move on the board
    LINE = "line"                  # a sequence -- calculation rows need this
    CHOICE = "choice"              # pick among offered assessments
    ORDER = "order"                # put candidate moves in order


class Assistance:
    """What help the player had. Decides evidence eligibility."""

    NONE = "none"
    HINTED = "hinted"
    REVEALED = "revealed"


@dataclass(frozen=True)
class AssessmentItem:
    """A question that knows what it is for and what it cannot prove.

    Every field here is required by the brief: a specific diagnostic
    purpose, an independently verified answer, the canonical ids it can
    inform, the eligible denominator unit, and explicit limitations.
    An item missing any of them is refused by `validate_item`.
    """

    item_id: str
    purpose: str                       # what this question is FOR, in words
    canonical_ids: Tuple[str, ...]     # rows this item can inform
    form: str                          # one of ItemForm
    fen: str
    #: The verified answer. `answers` holds every accepted response;
    #: for a LINE form each entry is a full sequence.
    answers: Tuple[Any, ...]
    verified_by: str                   # how the answer was established
    denominator_unit: str              # what one eligible opportunity IS
    limitations: str                   # what this item can NOT establish
    prompt: str = ""
    hints: Tuple[str, ...] = ()
    feedback_correct: str = ""
    feedback_wrong: str = ""
    #: Where the position came from, so personalised items can be
    #: preferred and so evidence can say whether it was the player's own.
    source: str = "bank"              # "own_game" | "weakness" | "bank"
    source_game_id: Optional[str] = None
    #: Set when the item is a delayed re-ask of an earlier one.
    retention_of: Optional[str] = None
    captures_confidence: bool = False

    # -- what this position can honestly establish -------------------
    #: Why the position is being shown. A position already reviewed with
    #: the concept named can show correction; it cannot show the player
    #: would find the idea unaided somewhere new. See
    #: data/assessment_row_contracts.EvidenceMode.
    mode: str = "independent"
    #: Times this player has seen THIS position before, in any surface.
    prior_exposure: int = 0
    #: True when the concept was named to him for this position --
    #: in a review caption, a lesson, or the prompt itself.
    concept_disclosed: bool = False
    #: True when he has previously been shown the solution here.
    solution_seen_before: bool = False
    #: True when this position came from a game he has already reviewed.
    previously_reviewed: bool = False
    #: Stratification keys for the denominator. CG-15-12's ruling
    #: requires the denominator stratified by assessment mode, sequence
    #: depth and complexity, so those travel with the item and onto the
    #: answer event. Pairs rather than a dict to stay immutable.
    strata: Tuple[Tuple[str, str], ...] = ()

    @property
    def is_novel(self) -> bool:
        """Has he met this position and its answer before?"""
        return not (self.prior_exposure or self.concept_disclosed
                    or self.solution_seen_before or self.previously_reviewed)

    def effective_mode(self) -> str:
        """The mode this item may actually claim, given its exposure.

        An item declared `independent` that the player has already
        reviewed is a diagnostic replay whatever its declaration says.
        Demoting it here means a mislabelled item cannot inflate an
        independent-recognition row; it just evidences less.
        """
        from data.assessment_row_contracts import EvidenceMode
        if self.mode == EvidenceMode.TRANSFER and self.is_novel:
            return EvidenceMode.TRANSFER
        if self.is_novel:
            return EvidenceMode.INDEPENDENT
        return EvidenceMode.DIAGNOSTIC_REPLAY

    def public(self) -> Dict[str, Any]:
        """What the player's browser may see. Never the answer."""
        return {
            "item_id": self.item_id,
            "form": self.form,
            "fen": self.fen,
            "prompt": self.prompt,
            "hint_count": len(self.hints),
            "captures_confidence": self.captures_confidence,
            "source": self.source,
        }


REQUIRED_ITEM_FIELDS = (
    "item_id", "purpose", "canonical_ids", "form", "fen", "answers",
    "verified_by", "denominator_unit", "limitations",
)


def validate_item(item: AssessmentItem) -> List[str]:
    """Problems that must stop an item being asked. Empty list is good.

    An ungraded or unexplained question still costs the player a minute
    and then cannot inform anything, which is the worst trade available.
    """
    bad: List[str] = []
    for name in REQUIRED_ITEM_FIELDS:
        value = getattr(item, name, None)
        if value is None or (isinstance(value, (str, tuple, list))
                             and len(value) == 0):
            bad.append("%s is empty" % name)
    if item.form not in vars(ItemForm).values():
        bad.append("form %r is not a known ItemForm" % (item.form,))
    for cid in item.canonical_ids:
        if not (isinstance(cid, str) and cid.startswith("CG-")):
            bad.append("canonical id %r is not a catalogue id" % (cid,))
    if item.form == ItemForm.LINE and not all(
            isinstance(a, (list, tuple)) and a for a in item.answers):
        bad.append("a LINE item needs each answer to be a sequence")
    try:
        import chess
        chess.Board(item.fen)
    except Exception:                                          # noqa: BLE001
        bad.append("fen does not parse")
    return bad


# ---------------------------------------------------------------------
# Grading
# ---------------------------------------------------------------------
def grade(item: AssessmentItem, response: Mapping[str, Any]) -> bool:
    """Is the response one of the verified answers?

    Notation is normalised through the project's own parser so a UCI
    answer and the same move in SAN are not counted as different: that
    mix has already voided one measurement run here.
    """
    if item.form == ItemForm.LINE:
        given = list(response.get("line") or ())
        for accepted in item.answers:
            if _same_line(item.fen, given, list(accepted)):
                return True
        return False
    if item.form in (ItemForm.MOVE, ItemForm.ONE_TAP):
        given = response.get("move") or response.get("square") or ""
        return any(_same_move(item.fen, given, a) for a in item.answers)
    given = response.get("choice")
    if item.form == ItemForm.ORDER:
        given = list(response.get("order") or ())
        return any(list(a) == given for a in item.answers)
    return any(given == a for a in item.answers)


def _parse(board, raw):
    from services.stored_line_verifier import parse_legal_move
    return parse_legal_move(board, raw)


def _same_move(fen: str, given: Any, accepted: Any) -> bool:
    if given is None or accepted is None:
        return False
    if str(given).strip().lower() == str(accepted).strip().lower():
        return True
    try:
        import chess
        board = chess.Board(fen)
    except Exception:                                          # noqa: BLE001
        return False
    a, b = _parse(board, given), _parse(board, accepted)
    return a is not None and a == b


def _same_line(fen: str, given: Sequence[Any],
               accepted: Sequence[Any]) -> bool:
    if len(given) != len(accepted) or not given:
        return False
    try:
        import chess
        board = chess.Board(fen)
    except Exception:                                          # noqa: BLE001
        return False
    for g, a in zip(given, accepted):
        mg, ma = _parse(board, g), _parse(board, a)
        if mg is None or ma is None or mg != ma:
            return False
        board.push(ma)
    return True


# ---------------------------------------------------------------------
# Choosing what to ask: uncertainty first
# ---------------------------------------------------------------------
@dataclass(frozen=True)
class Uncertainty:
    """How little we know about one canonical id for one player."""

    detector_id: str
    answers_held: int
    distinct_days: int
    is_named_weakness: bool
    score: float
    reason: str


def uncertainty_ranking(detector_ids: Iterable[str],
                        evidence_counts: Mapping[str, Tuple[int, int]],
                        named_weaknesses: Iterable[str] = ()) -> List[Uncertainty]:
    """Rank ids by how much a single answer would teach us.

    Deliberately simple and explainable: an id with no evidence is the
    most valuable question we can ask, an id already at the claim floor
    is the least, and a named weakness breaks ties upward because the
    player came here about it.

    `evidence_counts` maps detector id -> (answers_held, distinct_days).
    """
    weak = {w for w in named_weaknesses}
    out: List[Uncertainty] = []
    for did in detector_ids:
        held, days = evidence_counts.get(did, (0, 0))
        if held == 0:
            score, why = 1.0, "nothing has ever been asked about this"
        elif held < MIN_ANSWERS_FOR_A_CLAIM or days < MIN_DISTINCT_DAYS_FOR_A_CLAIM:
            score, why = 0.6, "some evidence, below the floor for a claim"
        else:
            score, why = 0.15, "already at the floor; re-asking adds little"
        if did in weak:
            score += 0.25
            why += "; named as a weakness for this player"
        out.append(Uncertainty(detector_id=did, answers_held=held,
                               distinct_days=days,
                               is_named_weakness=did in weak,
                               score=round(score, 3), reason=why))
    out.sort(key=lambda u: (-u.score, u.detector_id))
    return out


def select_items(items: Sequence[AssessmentItem],
                 ranking: Sequence[Uncertainty],
                 *, limit: int = MAX_ITEMS_PER_SESSION,
                 exclude_item_ids: Iterable[str] = ()) -> List[AssessmentItem]:
    """Pick one to three valid items covering the most uncertain ids.

    One item per canonical id per session: asking the same construct
    three times in one sitting measures one thing three times and still
    gives one independent observation.
    """
    limit = max(MIN_ITEMS_PER_SESSION, min(int(limit), MAX_ITEMS_PER_SESSION))
    done = {str(x) for x in exclude_item_ids}
    order = {u.detector_id: i for i, u in enumerate(ranking)}
    usable = [it for it in items
              if it.item_id not in done and not validate_item(it)]

    def key(it: AssessmentItem) -> Tuple[int, int, str]:
        best = min((order.get(c, 10 ** 6) for c in it.canonical_ids),
                   default=10 ** 6)
        # Prefer the player's own position when uncertainty ties.
        own = 0 if it.source in ("own_game", "weakness") else 1
        return (best, own, it.item_id)

    picked: List[AssessmentItem] = []
    claimed: set = set()
    for it in sorted(usable, key=key):
        if len(picked) >= limit:
            break
        if claimed & set(it.canonical_ids):
            continue
        picked.append(it)
        claimed |= set(it.canonical_ids)
    return picked


# ---------------------------------------------------------------------
# The session, on the existing event model
# ---------------------------------------------------------------------
def _event(event_type: str, key: str, **values: Any) -> Dict[str, Any]:
    return {
        "event_id": str(uuid.uuid4()),
        "event_type": event_type,
        "idempotency_key": key,
        "occurred_at": datetime.now(timezone.utc),
        **values,
    }


def new_session(user_id: str, items: Sequence[AssessmentItem], *,
                cohort: str, entry_point: str,
                session_id: Optional[str] = None) -> Dict[str, Any]:
    """A session document, with an impression recorded per item.

    `item_offered` is the event nothing recorded before. Without it an
    impression cannot be told from a refusal, which is exactly why
    "nobody uses the assessment" could not be diagnosed until the flags
    were read off the live server.

    `cohort` separates internal, reviewer, academy and ordinary players
    at write time, because separating them afterwards needs a join
    nobody remembers to do.
    """
    now = datetime.now(timezone.utc)
    sid = session_id or ("micro_%s" % uuid.uuid4().hex)
    events = [_event("assessment_offered", "offer:%s" % sid,
                     item_count=len(items), entry_point=entry_point,
                     cohort=cohort, evidence_eligible=False)]
    for it in items:
        events.append(_event("item_offered", "offer:%s:%s" % (sid, it.item_id),
                             item_id=it.item_id,
                             canonical_ids=list(it.canonical_ids),
                             purpose=it.purpose, form=it.form,
                             source=it.source, evidence_eligible=False))
    return {
        "session_id": sid,
        "user_id": user_id,
        "lesson_type": LESSON_TYPE,
        "schema_version": SCHEMA_VERSION,
        "cohort": cohort,
        "entry_point": entry_point,
        "status": "active",
        "current_index": 0,
        "items": [_stored_item(it) for it in items],
        "item_states": {},
        "events": events,
        "created_at": now,
        "updated_at": now,
    }


def _stored_item(it: AssessmentItem) -> Dict[str, Any]:
    return {
        "item_id": it.item_id, "purpose": it.purpose,
        "canonical_ids": list(it.canonical_ids), "form": it.form,
        "fen": it.fen, "answers": list(it.answers),
        "verified_by": it.verified_by,
        "denominator_unit": it.denominator_unit,
        "limitations": it.limitations, "prompt": it.prompt,
        "hints": list(it.hints), "source": it.source,
        "source_game_id": it.source_game_id,
        "retention_of": it.retention_of,
        "captures_confidence": it.captures_confidence,
        "mode": it.mode,
        "prior_exposure": int(it.prior_exposure),
        "concept_disclosed": bool(it.concept_disclosed),
        "solution_seen_before": bool(it.solution_seen_before),
        "previously_reviewed": bool(it.previously_reviewed),
        "strata": {k: v for k, v in it.strata},
        "feedback_correct": it.feedback_correct,
        "feedback_wrong": it.feedback_wrong,
    }


def item_from_stored(row: Mapping[str, Any]) -> AssessmentItem:
    return AssessmentItem(
        item_id=str(row.get("item_id") or ""),
        purpose=str(row.get("purpose") or ""),
        canonical_ids=tuple(row.get("canonical_ids") or ()),
        form=str(row.get("form") or ItemForm.ONE_TAP),
        fen=str(row.get("fen") or ""),
        answers=tuple(row.get("answers") or ()),
        verified_by=str(row.get("verified_by") or ""),
        denominator_unit=str(row.get("denominator_unit") or ""),
        limitations=str(row.get("limitations") or ""),
        prompt=str(row.get("prompt") or ""),
        hints=tuple(row.get("hints") or ()),
        feedback_correct=str(row.get("feedback_correct") or ""),
        feedback_wrong=str(row.get("feedback_wrong") or ""),
        source=str(row.get("source") or "bank"),
        source_game_id=row.get("source_game_id"),
        retention_of=row.get("retention_of"),
        captures_confidence=bool(row.get("captures_confidence")),
        mode=str(row.get("mode") or "independent"),
        prior_exposure=int(row.get("prior_exposure") or 0),
        concept_disclosed=bool(row.get("concept_disclosed")),
        solution_seen_before=bool(row.get("solution_seen_before")),
        previously_reviewed=bool(row.get("previously_reviewed")),
        strata=tuple(sorted((str(k), str(v)) for k, v in
                            (row.get("strata") or {}).items())),
    )


def answer_event(item: AssessmentItem, response: Mapping[str, Any], *,
                 key: str, attempt_number: int, hint_level: int,
                 revealed: bool) -> Tuple[Dict[str, Any], bool, str]:
    """Grade one response and build the event that records it.

    Returns (event, correct, assistance). Evidence eligibility is
    decided HERE and stored, rather than recomputed later by whoever
    happens to read the row: a first unaided attempt is evidence, and
    anything else is not, with the reason kept beside it.
    """
    correct = grade(item, response)
    if revealed:
        assistance = Assistance.REVEALED
    elif hint_level > 0:
        assistance = Assistance.HINTED
    else:
        assistance = Assistance.NONE
    eligible = bool(assistance == Assistance.NONE and attempt_number == 1)
    reason = None
    if not eligible:
        reason = ("answer was assisted (%s)" % assistance
                  if assistance != Assistance.NONE
                  else "not the first attempt at this item")
    ev = _event(
        "answer_submitted", key, item_id=item.item_id,
        canonical_ids=list(item.canonical_ids),
        response=dict(response), result="correct" if correct else "wrong",
        attempt_number=int(attempt_number), hint_level=int(hint_level),
        revealed=bool(revealed), assistance=assistance,
        confidence=response.get("confidence"),
        reasoning=response.get("reasoning"),
        active_ms=response.get("active_ms"),
        evidence_eligible=eligible, rejection_reason=reason,
        denominator_unit=item.denominator_unit,
        limitations=item.limitations, source=item.source,
        # What this position may claim, recorded WITH the answer so a
        # later reader cannot quietly promote a replay to an
        # independent assessment.
        mode=item.effective_mode(), declared_mode=item.mode,
        prior_exposure=int(item.prior_exposure),
        concept_disclosed=bool(item.concept_disclosed),
        solution_seen_before=bool(item.solution_seen_before),
        previously_reviewed=bool(item.previously_reviewed),
        is_novel=item.is_novel,
        retention_of=item.retention_of,
        # One answer, several rows. Kept so shared evidence stays
        # traceable and cannot be counted as independent observations.
        shared_with=[c for c in item.canonical_ids],
        evidence_key="%s:%s" % (key, item.item_id),
        strata={k: v for k, v in item.strata},
    )
    return ev, correct, assistance


def feedback_for(item: AssessmentItem, correct: bool) -> str:
    """Said only AFTER the answer and any confidence are recorded.

    Showing it earlier would teach the player the answer to the thing
    being measured, and the measurement would then be of our feedback.
    """
    if correct:
        return item.feedback_correct or "That's it."
    return item.feedback_wrong or "Not this time — here is what to look at."


def skip_event(item_id: str, *, key: str, reason: str = "") -> Dict[str, Any]:
    """Skipping is a first-class outcome, not an abandonment."""
    return _event("item_skipped", key, item_id=item_id,
                  skip_reason=reason or "player skipped",
                  evidence_eligible=False,
                  rejection_reason="player skipped the item")


# ---------------------------------------------------------------------
# The single interface the 37 rows read
# ---------------------------------------------------------------------
@dataclass(frozen=True)
class AssessmentEvidence:
    """What the engine can honestly tell one detector about one player."""

    detector_id: str
    user_id: str
    kind: str                       # "construct" | "process"
    answers_held: int = 0
    correct: int = 0
    distinct_days: int = 0
    offered: int = 0
    started: int = 0
    skipped: int = 0
    hinted: int = 0
    revealed: int = 0
    median_active_ms: Optional[int] = None
    detail: Dict[str, Any] = field(default_factory=dict)
    abstain_reason: Optional[str] = None

    @property
    def available(self) -> bool:
        return self.abstain_reason is None

    @property
    def supports_a_claim(self) -> bool:
        """Never true off one answer."""
        return (self.available
                and self.answers_held >= MIN_ANSWERS_FOR_A_CLAIM
                and self.distinct_days >= MIN_DISTINCT_DAYS_FOR_A_CLAIM)


#: Rows that read the telemetry of the attempt rather than its chess.
PROCESS_ROWS = frozenset({
    "CG-23-03", "CG-23-04", "CG-23-05", "CG-23-06", "CG-23-07", "CG-23-08",
    "CG-23-09", "CG-23-10", "CG-23-11", "CG-23-12", "CG-23-13", "CG-23-14",
    "CG-23-15", "CG-23-16", "CG-23-17", "CG-23-18", "CG-23-20",
})


def evidence_from_events(detector_id: str, user_id: str,
                         sessions: Sequence[Mapping[str, Any]]
                         ) -> AssessmentEvidence:
    """Read one detector's evidence out of this player's sessions.

    The ONE interface. A process row gets attempt telemetry across every
    item; a construct row gets only answers to items that named it.
    """
    kind = "process" if detector_id in PROCESS_ROWS else "construct"
    offered = started = skipped = hinted = revealed = 0
    answers = 0
    correct = 0
    days: set = set()
    times: List[int] = []

    for s in sessions or ():
        if s.get("lesson_type") != LESSON_TYPE:
            continue
        for ev in s.get("events") or ():
            t = ev.get("event_type")
            ids = set(ev.get("canonical_ids") or ())
            relevant = (kind == "process") or (detector_id in ids)
            if t == "item_offered":
                if relevant:
                    offered += 1
            elif t == "assessment_offered":
                if kind == "process":
                    started += 0        # an offer is not a start
            elif t == "item_skipped":
                if relevant:
                    skipped += 1
            elif t == "hint_requested":
                if relevant:
                    hinted += 1
            elif t == "item_revealed":
                if relevant:
                    revealed += 1
            elif t == "answer_submitted":
                if not relevant:
                    continue
                started += 1
                if ev.get("hint_level"):
                    hinted += 1
                if ev.get("revealed"):
                    revealed += 1
                if ev.get("active_ms") is not None:
                    try:
                        times.append(int(ev["active_ms"]))
                    except (TypeError, ValueError):
                        pass
                if not ev.get("evidence_eligible"):
                    continue
                answers += 1
                if ev.get("result") == "correct":
                    correct += 1
                when = ev.get("occurred_at")
                if when is not None:
                    days.add(str(when)[:10])

    median = None
    if times:
        times.sort()
        median = times[len(times) // 2]

    ev = AssessmentEvidence(
        detector_id=detector_id, user_id=user_id, kind=kind,
        answers_held=answers, correct=correct, distinct_days=len(days),
        offered=offered, started=started, skipped=skipped, hinted=hinted,
        revealed=revealed, median_active_ms=median,
    )
    if offered == 0 and started == 0:
        return replace(ev, abstain_reason=(
            "this player has never been offered an item that informs %s"
            % detector_id))
    if kind == "construct" and answers == 0:
        return replace(ev, abstain_reason=(
            "items were offered but no unaided first answer was recorded, "
            "so nothing here is evidence about %s" % detector_id))
    if kind == "process" and started == 0:
        return replace(ev, abstain_reason=(
            "items were offered and none was attempted, which measures "
            "delivery rather than %s" % detector_id))
    return ev


# ---------------------------------------------------------------------
# Proficiency, per dimension, able to go down again
# ---------------------------------------------------------------------
class Proficiency:
    """State of one dimension for one player and one concept."""

    UNEVIDENCED = "unevidenced"      # nothing eligible has been seen
    EMERGING = "emerging"            # some positive evidence, below floor
    EVIDENCED = "evidenced"          # floor met on recent evidence
    DECLINING = "declining"          # was evidenced, recent evidence worse
    CONTRADICTED = "contradicted"    # floor met for failure, not success


#: How many of the most recent eligible observations decide the state.
#: A fixed window is what lets a dimension fall again: evidence from
#: six months ago does not keep a skill alive, and one bad answer does
#: not erase a year of good ones either.
RECENT_WINDOW = 6


@dataclass(frozen=True)
class DimensionState:
    detector_id: str
    dimension: str
    state: str
    observations: int = 0
    correct: int = 0
    distinct_days: int = 0
    recent_correct: int = 0
    recent_total: int = 0
    required: int = 0
    reason: str = ""


def dimension_state(detector_id: str, dimension: str,
                    observations: Sequence[Mapping[str, Any]],
                    *, required: Optional[int] = None) -> DimensionState:
    """Judge one dimension from the observations that may speak to it.

    Three rules the 2026-12-03 review required, and the previous version
    of this code broke:

      * two unaided correct answers on two days is INITIAL POSITIVE
        EVIDENCE, not mastery. Nothing here returns a word like
        "mastered";
      * one incorrect answer must NOT permanently revoke anything. It
        moves the recent window, and the window can move back;
      * improvement and deterioration are both representable, so the
        state is read off recent evidence rather than a lifetime tally.

    `observations` are dicts with `correct`, `day` and `mode`, already
    filtered to eligible ones.
    """
    from data.assessment_row_contracts import contract_for, mode_supports

    contract = contract_for(detector_id)
    if required is None:
        required = contract.min_observations if contract else MIN_ANSWERS_FOR_A_CLAIM

    usable = [o for o in observations
              if mode_supports(str(o.get("mode") or ""), dimension)]
    if not usable:
        why = ("no eligible observation speaks to %s" % dimension)
        if observations:
            why = ("observations exist but none was collected in a mode "
                   "that can evidence %s" % dimension)
        return DimensionState(detector_id=detector_id, dimension=dimension,
                              state=Proficiency.UNEVIDENCED,
                              observations=0, required=required, reason=why)

    ordered = sorted(usable, key=lambda o: str(o.get("day") or ""))
    total = len(ordered)
    correct = sum(1 for o in ordered if o.get("correct"))
    days = len({str(o.get("day")) for o in ordered})
    recent = ordered[-RECENT_WINDOW:]
    r_total = len(recent)
    r_correct = sum(1 for o in recent if o.get("correct"))

    floor_met = (r_total >= required
                 and days >= MIN_DISTINCT_DAYS_FOR_A_CLAIM)
    ever_met = total >= required and correct >= required

    if floor_met and r_correct == r_total:
        state = Proficiency.EVIDENCED
        reason = ("the last %d eligible observations were all correct, "
                  "across %d days" % (r_total, days))
    elif floor_met and r_correct == 0:
        state = Proficiency.CONTRADICTED
        reason = ("the last %d eligible observations were all incorrect"
                  % r_total)
    elif ever_met and r_correct < r_total:
        state = Proficiency.DECLINING
        reason = ("was evidenced before; %d of the last %d are correct, so "
                  "this may be slipping rather than lost"
                  % (r_correct, r_total))
    else:
        state = Proficiency.EMERGING
        reason = ("%d correct of %d eligible observations over %d days; the "
                  "floor is %d on at least %d days, and this is positive "
                  "evidence rather than a settled ability"
                  % (correct, total, days, required,
                     MIN_DISTINCT_DAYS_FOR_A_CLAIM))
    return DimensionState(
        detector_id=detector_id, dimension=dimension, state=state,
        observations=total, correct=correct, distinct_days=days,
        recent_correct=r_correct, recent_total=r_total, required=required,
        reason=reason)


def observations_for(detector_id: str,
                     sessions: Sequence[Mapping[str, Any]]
                     ) -> List[Dict[str, Any]]:
    """Eligible observations for one row, de-duplicated.

    One answer tagged with several canonical ids is ONE observation for
    each of them, and must never become several observations for any one
    of them. `evidence_key` is what makes that checkable, so a replayed
    or re-delivered event cannot inflate a count.
    """
    seen: set = set()
    out: List[Dict[str, Any]] = []
    for s in sessions or ():
        if s.get("lesson_type") != LESSON_TYPE:
            continue
        for ev in s.get("events") or ():
            if ev.get("event_type") != "answer_submitted":
                continue
            if detector_id not in set(ev.get("canonical_ids") or ()):
                continue
            if not ev.get("evidence_eligible"):
                continue
            key = ev.get("evidence_key") or ev.get("event_id")
            if key in seen:
                continue
            seen.add(key)
            out.append({
                "correct": ev.get("result") == "correct",
                "day": str(ev.get("occurred_at") or "")[:10],
                "mode": ev.get("mode"),
                "shared_with": list(ev.get("shared_with") or ()),
                "evidence_key": key,
            })
    return out


def profile(detector_id: str, user_id: str,
            sessions: Sequence[Mapping[str, Any]]) -> Dict[str, DimensionState]:
    """Every dimension's state for one row. The coach reads this."""
    from data.assessment_row_contracts import ALL_DIMENSIONS
    obs = observations_for(detector_id, sessions)
    return {d: dimension_state(detector_id, d, obs) for d in ALL_DIMENSIONS}


def initial_positive_evidence(detector_id: str,
                              sessions: Sequence[Mapping[str, Any]]) -> bool:
    """Two unaided correct answers on two days, in a mode that counts.

    Named for what it is. It is the floor for the coach to ACT on a
    concept, and it is not mastery of anything.
    """
    obs = observations_for(detector_id, sessions)
    good = [o for o in obs if o.get("correct")]
    return (len(good) >= MIN_ANSWERS_FOR_A_CLAIM
            and len({o["day"] for o in good}) >= MIN_DISTINCT_DAYS_FOR_A_CLAIM)
