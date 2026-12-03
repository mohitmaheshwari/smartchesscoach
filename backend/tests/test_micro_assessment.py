"""The micro-assessment engine: one interface, 37 readers, and no shortcuts.

Each test here guards a rule Mohit set on 2026-12-03 rather than a
preference of mine:

  * one to three items, never the twenty-item shape this replaces;
  * choose by uncertainty about the individual player;
  * feedback only after the answer and any confidence are captured;
  * skipping and resuming are outcomes, not failures;
  * do not force three taps when the construct needs a line;
  * every item carries purpose, verified answer, canonical ids,
    denominator, assistance status and limitations;
  * the 37 rows read ONE interface;
  * no mastery from a single successful answer.
"""
from __future__ import annotations

import os
import sys
from datetime import datetime, timedelta, timezone

import chess
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from data.assessment_row_contracts import (                    # noqa: E402
    ALL_DIMENSIONS, Dimension, EvidenceMode, mode_supports,
)
from services.micro_assessment import (                        # noqa: E402
    MAX_ITEMS_PER_SESSION, MIN_ANSWERS_FOR_A_CLAIM,
    MIN_DISTINCT_DAYS_FOR_A_CLAIM, PROCESS_ROWS, RECENT_WINDOW, Assistance,
    AssessmentItem, ItemForm, LESSON_TYPE, Proficiency, answer_event,
    dimension_state, evidence_from_events, feedback_for, grade,
    initial_positive_evidence, item_from_stored, new_session,
    observations_for, profile, select_items, skip_event, uncertainty_ranking,
    validate_item,
)

START = chess.STARTING_FEN


def item(item_id="i1", canonical=("CG-15-01",), form=ItemForm.MOVE,
         answers=("e2e4",), fen=START, source="bank", **kw):
    """A valid item, with any field overridable -- including to empty.

    Defaults go through a dict so an override such as purpose="" reaches
    the constructor instead of colliding with a positional default.
    """
    fields = {
        "item_id": item_id,
        "purpose": "can he see a one-move tactic",
        "canonical_ids": tuple(canonical),
        "form": form,
        "fen": fen,
        "answers": tuple(answers),
        "verified_by": "engine, depth 18, verified line",
        "denominator_unit": "one position where exactly one move wins material",
        "limitations": "an exercise shows what he CAN do, never what he does "
                       "in a real game",
        "prompt": "Find the move.",
        "source": source,
    }
    fields.update(kw)
    return AssessmentItem(**fields)


# ------------------------------------------------- the item contract
def test_a_valid_item_passes():
    assert validate_item(item()) == []


@pytest.mark.parametrize("field_name", [
    "purpose", "canonical_ids", "verified_by", "denominator_unit",
    "limitations", "answers",
])
def test_an_item_missing_any_required_field_is_refused(field_name):
    """An ungraded or unexplained question costs a minute and proves nothing."""
    blank = () if field_name in ("canonical_ids", "answers") else ""
    bad = item(**{field_name: blank})
    problems = validate_item(bad)
    assert problems, "expected %s to be required" % field_name
    assert any(field_name in p for p in problems)


def test_a_non_catalogue_canonical_id_is_refused():
    assert any("not a catalogue id" in p
               for p in validate_item(item(canonical=("tactics",))))


def test_an_unparseable_position_is_refused():
    assert any("fen does not parse" in p
               for p in validate_item(item(fen="not a fen")))


def test_a_line_item_must_offer_sequences_not_single_moves():
    """The construct needs a line, so the answer has to be one."""
    bad = item(form=ItemForm.LINE, answers=("e2e4",))
    assert any("needs each answer to be a sequence" in p
               for p in validate_item(bad))
    good = item(form=ItemForm.LINE, answers=(("e2e4", "e7e5", "g1f3"),))
    assert validate_item(good) == []


def test_public_item_never_leaks_the_answer():
    pub = item().public()
    blob = repr(pub)
    assert "e2e4" not in blob and "answers" not in pub
    assert pub["hint_count"] == 0


# ------------------------------------------------------------ grading
def test_grading_accepts_the_same_move_in_either_notation():
    """SAN against UCI has already voided one measurement run here."""
    assert grade(item(answers=("e2e4",)), {"move": "e4"})
    assert grade(item(answers=("e4",)), {"move": "e2e4"})
    assert not grade(item(answers=("e2e4",)), {"move": "d2d4"})


def test_grading_a_line_requires_every_move_in_order():
    it = item(form=ItemForm.LINE, answers=(("e2e4", "e7e5", "g1f3"),))
    assert grade(it, {"line": ["e4", "e5", "Nf3"]})
    assert not grade(it, {"line": ["e4", "e5"]})            # too short
    assert not grade(it, {"line": ["e4", "e5", "b1c3"]})    # wrong last move
    assert not grade(it, {"line": []})


def test_grading_an_illegal_response_is_wrong_not_an_error():
    assert grade(item(answers=("e2e4",)), {"move": "e2e9"}) is False


# ------------------------------------------- uncertainty and selection
def test_an_unasked_id_outranks_one_already_at_the_floor():
    r = uncertainty_ranking(
        ["CG-15-01", "CG-15-02"],
        {"CG-15-02": (MIN_ANSWERS_FOR_A_CLAIM, MIN_DISTINCT_DAYS_FOR_A_CLAIM)})
    assert r[0].detector_id == "CG-15-01"
    assert "never been asked" in r[0].reason or "nothing has ever" in r[0].reason
    assert r[1].score < r[0].score


def test_a_named_weakness_breaks_a_tie_upward():
    plain = uncertainty_ranking(["CG-15-01"], {})[0]
    weak = uncertainty_ranking(["CG-15-01"], {}, ["CG-15-01"])[0]
    assert weak.score > plain.score
    assert weak.is_named_weakness
    assert "weakness" in weak.reason


def test_selection_never_exceeds_three_items():
    items = [item(item_id="i%d" % n, canonical=("CG-15-%02d" % n,))
             for n in range(1, 9)]
    ranking = uncertainty_ranking([c for it in items for c in it.canonical_ids], {})
    picked = select_items(items, ranking, limit=99)
    assert len(picked) == MAX_ITEMS_PER_SESSION == 3


def test_selection_asks_the_most_uncertain_id_first():
    a = item(item_id="known", canonical=("CG-15-01",))
    b = item(item_id="unknown", canonical=("CG-15-02",))
    ranking = uncertainty_ranking(
        ["CG-15-01", "CG-15-02"],
        {"CG-15-01": (5, 5)})
    picked = select_items([a, b], ranking, limit=1)
    assert [p.item_id for p in picked] == ["unknown"]


def test_selection_prefers_the_players_own_position_on_a_tie():
    bank = item(item_id="bank", canonical=("CG-15-01",), source="bank")
    own = item(item_id="own", canonical=("CG-15-01",), source="own_game")
    ranking = uncertainty_ranking(["CG-15-01"], {})
    assert select_items([bank, own], ranking, limit=1)[0].item_id == "own"


def test_selection_asks_one_item_per_construct_per_session():
    """Three questions about one construct is still one observation."""
    items = [item(item_id="a", canonical=("CG-15-01",)),
             item(item_id="b", canonical=("CG-15-01",)),
             item(item_id="c", canonical=("CG-15-02",))]
    ranking = uncertainty_ranking(["CG-15-01", "CG-15-02"], {})
    picked = select_items(items, ranking, limit=3)
    assert len(picked) == 2
    assert {c for p in picked for c in p.canonical_ids} == {
        "CG-15-01", "CG-15-02"}


def test_selection_skips_invalid_and_already_answered_items():
    broken = item(item_id="broken", purpose="")
    done = item(item_id="done")
    fresh = item(item_id="fresh", canonical=("CG-15-02",))
    ranking = uncertainty_ranking(["CG-15-01", "CG-15-02"], {})
    picked = select_items([broken, done, fresh], ranking,
                          exclude_item_ids=["done"])
    assert [p.item_id for p in picked] == ["fresh"]


# -------------------------------------------------------- the session
def test_a_new_session_records_an_impression_per_item():
    """item_offered is the event nothing recorded before.

    Without it an impression cannot be told from a refusal -- which is
    exactly why 'nobody uses the assessment' could not be diagnosed
    until the live flags were read.
    """
    items = [item(item_id="a"), item(item_id="b", canonical=("CG-15-02",))]
    s = new_session("u1", items, cohort="academy", entry_point="home")
    kinds = [e["event_type"] for e in s["events"]]
    assert kinds.count("assessment_offered") == 1
    assert kinds.count("item_offered") == 2
    assert s["cohort"] == "academy" and s["entry_point"] == "home"
    assert s["lesson_type"] == LESSON_TYPE
    assert all(e.get("evidence_eligible") is False for e in s["events"])


def test_stored_items_round_trip():
    before = item(form=ItemForm.LINE, answers=(("e2e4", "e7e5"),),
                  captures_confidence=True, source="own_game",
                  source_game_id="g1")
    s = new_session("u1", [before], cohort="ordinary", entry_point="review")
    after = item_from_stored(s["items"][0])
    assert after.canonical_ids == before.canonical_ids
    assert after.form == before.form
    assert after.captures_confidence and after.source_game_id == "g1"
    assert validate_item(after) == []


def test_a_first_unaided_answer_is_evidence_and_a_hinted_one_is_not():
    it = item()
    ev, correct, assist = answer_event(
        it, {"move": "e4"}, key="k1", attempt_number=1, hint_level=0,
        revealed=False)
    assert correct and assist == Assistance.NONE
    assert ev["evidence_eligible"] is True and ev["rejection_reason"] is None
    assert ev["canonical_ids"] == ["CG-15-01"]
    assert ev["denominator_unit"] and ev["limitations"]

    ev2, _, assist2 = answer_event(
        it, {"move": "e4"}, key="k2", attempt_number=1, hint_level=1,
        revealed=False)
    assert assist2 == Assistance.HINTED
    assert ev2["evidence_eligible"] is False
    assert "assisted" in ev2["rejection_reason"]


def test_a_second_attempt_is_not_evidence_even_unaided():
    ev, _, _ = answer_event(item(), {"move": "e4"}, key="k", attempt_number=2,
                            hint_level=0, revealed=False)
    assert ev["evidence_eligible"] is False
    assert "first attempt" in ev["rejection_reason"]


def test_a_revealed_answer_is_recorded_as_revealed():
    ev, _, assist = answer_event(item(), {"move": "e4"}, key="k",
                                 attempt_number=1, hint_level=0,
                                 revealed=True)
    assert assist == Assistance.REVEALED
    assert ev["evidence_eligible"] is False


def test_confidence_and_active_time_are_captured_with_the_answer():
    ev, _, _ = answer_event(item(), {"move": "e4", "confidence": 2,
                                     "active_ms": 4200},
                            key="k", attempt_number=1, hint_level=0,
                            revealed=False)
    assert ev["confidence"] == 2 and ev["active_ms"] == 4200


def test_feedback_is_a_separate_call_from_grading():
    """Grading and feedback are different calls, so ordering is enforceable.

    This used to assert that the string "feedback" was absent from the
    source of answer_event. The 2026-12-03 review was right that this
    proved nothing: a comment would have tripped it and a variable named
    `fb` would have evaded it. The real guarantee -- that no
    correctness, explanation, solution or hint is returned before the
    response is persisted -- is proved behaviourally against the write
    path in tests/test_micro_assessment_store.py. What remains here is
    the narrow structural fact that feedback is obtainable only through
    its own function.
    """
    ev, correct, _ = answer_event(item(), {"move": "e4"}, key="k",
                                  attempt_number=1, hint_level=0,
                                  revealed=False)
    assert "feedback" not in ev and "solution" not in ev
    assert "answers" not in ev
    assert feedback_for(item(), True)
    assert feedback_for(item(), False)


def test_skipping_is_an_outcome_not_an_abandonment():
    ev = skip_event("i1", key="k")
    assert ev["event_type"] == "item_skipped"
    assert ev["evidence_eligible"] is False
    assert "skipped" in ev["rejection_reason"]


# ---------------------------------------- the one interface, 37 readers
def _session(events, cohort="ordinary"):
    return {"lesson_type": LESSON_TYPE, "cohort": cohort, "events": events}


def test_an_unoffered_detector_abstains_with_a_reason():
    e = evidence_from_events("CG-15-01", "u1", [])
    assert not e.available
    assert "never been offered" in e.abstain_reason
    assert not e.supports_a_claim


def test_offered_but_unanswered_construct_abstains_rather_than_scoring_zero():
    """Delivery failure must not read as the player failing."""
    s = _session([
        {"event_type": "item_offered", "canonical_ids": ["CG-15-01"]},
    ])
    e = evidence_from_events("CG-15-01", "u1", [s])
    assert not e.available
    assert "no unaided first answer" in e.abstain_reason
    assert e.offered == 1


def test_a_construct_row_reads_only_items_that_named_it():
    s = _session([
        {"event_type": "item_offered", "canonical_ids": ["CG-15-02"]},
        {"event_type": "answer_submitted", "canonical_ids": ["CG-15-02"],
         "result": "correct", "evidence_eligible": True,
         "occurred_at": "2026-12-01T10:00:00+00:00"},
    ])
    mine = evidence_from_events("CG-15-02", "u1", [s])
    assert mine.available and mine.answers_held == 1 and mine.correct == 1

    other = evidence_from_events("CG-15-01", "u1", [s])
    assert not other.available
    assert "never been offered" in other.abstain_reason


def test_a_process_row_reads_every_attempt_whatever_the_question_was():
    """CG-23-* measure the attempt, not the chess."""
    s = _session([
        {"event_type": "item_offered", "canonical_ids": ["CG-15-01"]},
        {"event_type": "item_offered", "canonical_ids": ["CG-16-08"]},
        {"event_type": "answer_submitted", "canonical_ids": ["CG-15-01"],
         "result": "wrong", "evidence_eligible": True, "hint_level": 1,
         "active_ms": 1000, "occurred_at": "2026-12-01T10:00:00+00:00"},
        {"event_type": "answer_submitted", "canonical_ids": ["CG-16-08"],
         "result": "correct", "evidence_eligible": True, "active_ms": 3000,
         "occurred_at": "2026-12-02T10:00:00+00:00"},
        {"event_type": "item_skipped", "canonical_ids": ["CG-16-08"]},
    ])
    for did in ("CG-23-03", "CG-23-04", "CG-23-13"):
        e = evidence_from_events(did, "u1", [s])
        assert e.available, did
        assert e.kind == "process"
        assert e.offered == 2 and e.started == 2 and e.skipped == 1
        assert e.median_active_ms in (1000, 3000)
    assert "CG-23-03" in PROCESS_ROWS


def test_a_process_row_abstains_when_nothing_was_attempted():
    s = _session([{"event_type": "item_offered",
                   "canonical_ids": ["CG-15-01"]}])
    e = evidence_from_events("CG-23-03", "u1", [s])
    assert not e.available
    assert "measures delivery" in e.abstain_reason


def test_assisted_answers_are_counted_but_are_not_evidence():
    s = _session([
        {"event_type": "item_offered", "canonical_ids": ["CG-15-01"]},
        {"event_type": "answer_submitted", "canonical_ids": ["CG-15-01"],
         "result": "correct", "evidence_eligible": False,
         "rejection_reason": "answer was assisted (hinted)", "hint_level": 2,
         "occurred_at": "2026-12-01T10:00:00+00:00"},
    ])
    e = evidence_from_events("CG-15-01", "u1", [s])
    assert not e.available              # no unaided answer exists
    assert e.hinted >= 1                # but the assistance is visible


def test_sessions_of_another_lesson_type_are_ignored():
    s = {"lesson_type": "board_geometry", "events": [
        {"event_type": "answer_submitted", "canonical_ids": ["CG-15-01"],
         "result": "correct", "evidence_eligible": True}]}
    e = evidence_from_events("CG-15-01", "u1", [s])
    assert not e.available


# ------------------------------- proficiency, per dimension, reversible
def _answer(day, result="correct", ids=("CG-23-08",),
            mode=EvidenceMode.INDEPENDENT, eligible=True, key=None):
    return {"event_type": "answer_submitted", "canonical_ids": list(ids),
            "result": result, "evidence_eligible": eligible, "mode": mode,
            "occurred_at": day + "T10:00:00+00:00",
            "shared_with": list(ids),
            "evidence_key": key or "%s:%s:%s" % (day, result, ids[0])}


def _obs(days_results, mode=EvidenceMode.INDEPENDENT):
    return [{"correct": r == "correct", "day": d, "mode": mode}
            for d, r in days_results]


def test_two_correct_answers_on_two_days_is_initial_evidence_not_mastery():
    """The review's correction: this is a floor to ACT on, not an ability."""
    evs = [{"event_type": "item_offered", "canonical_ids": ["CG-23-08"]},
           _answer("2026-12-01"), _answer("2026-12-02")]
    assert initial_positive_evidence("CG-23-08", [_session(evs)])
    # And nothing in the model reports it as mastery.
    st = dimension_state("CG-23-08", Dimension.INDEPENDENT_RECOGNITION,
                         _obs([("2026-12-01", "correct"),
                               ("2026-12-02", "correct")]), required=2)
    assert st.state == Proficiency.EVIDENCED
    assert "mastered" not in st.reason.lower()


def test_two_correct_answers_on_one_day_is_only_emerging():
    st = dimension_state("CG-23-08", Dimension.INDEPENDENT_RECOGNITION,
                         _obs([("2026-12-01", "correct"),
                               ("2026-12-01", "correct")]), required=2)
    assert st.state == Proficiency.EMERGING
    assert st.distinct_days == 1


def test_one_wrong_answer_does_not_permanently_revoke():
    """The defect the review caught. One miss must not erase the rest."""
    history = _obs([("2026-12-01", "correct"), ("2026-12-02", "correct"),
                    ("2026-12-03", "wrong")])
    st = dimension_state("CG-23-08", Dimension.INDEPENDENT_RECOGNITION,
                         history, required=2)
    assert st.state == Proficiency.DECLINING, st.reason
    assert "slipping rather than lost" in st.reason

    # ...and it can come back, which a permanent revocation forbids.
    recovered = history + _obs([("2026-12-04", "correct"),
                                ("2026-12-05", "correct")])
    back = dimension_state("CG-23-08", Dimension.INDEPENDENT_RECOGNITION,
                           recovered, required=2)
    assert back.state == Proficiency.DECLINING or back.recent_correct == 4
    # With the wrong answer out of the recent window entirely it is clean.
    clean = dimension_state(
        "CG-23-08", Dimension.INDEPENDENT_RECOGNITION,
        history + _obs([("2026-12-%02d" % d, "correct")
                        for d in range(4, 4 + RECENT_WINDOW)]), required=2)
    assert clean.state == Proficiency.EVIDENCED, clean.reason


def test_sustained_failure_is_contradicted_not_merely_unevidenced():
    st = dimension_state("CG-23-08", Dimension.INDEPENDENT_RECOGNITION,
                         _obs([("2026-12-01", "wrong"),
                               ("2026-12-02", "wrong")]), required=2)
    assert st.state == Proficiency.CONTRADICTED


def test_an_unevidenced_dimension_says_so_rather_than_failing():
    st = dimension_state("CG-23-08", Dimension.REAL_GAME_TRANSFER,
                         _obs([("2026-12-01", "correct")]), required=1)
    assert st.state == Proficiency.UNEVIDENCED
    assert "mode that can evidence" in st.reason


def test_every_dimension_is_reported_separately():
    evs = [{"event_type": "item_offered", "canonical_ids": ["CG-23-08"]},
           _answer("2026-12-01"), _answer("2026-12-02")]
    p = profile("CG-23-08", "u1", [_session(evs)])
    assert set(p) == set(ALL_DIMENSIONS)
    assert p[Dimension.REAL_GAME_TRANSFER].state == Proficiency.UNEVIDENCED
    assert p[Dimension.PROMPTED_RECOGNITION].state == Proficiency.UNEVIDENCED


# --------------------------------------------- evidence modes and reuse
def test_a_reviewed_own_game_position_cannot_claim_independence():
    """It shows correction. It cannot show he would find it somewhere new."""
    replay = item(source="own_game", previously_reviewed=True,
                  concept_disclosed=True, mode=EvidenceMode.INDEPENDENT)
    assert not replay.is_novel
    assert replay.effective_mode() == EvidenceMode.DIAGNOSTIC_REPLAY
    assert not mode_supports(replay.effective_mode(),
                             Dimension.INDEPENDENT_RECOGNITION)
    assert mode_supports(replay.effective_mode(),
                         Dimension.PROMPTED_RECOGNITION)


def test_a_declared_independent_item_is_demoted_by_prior_exposure():
    seen = item(mode=EvidenceMode.INDEPENDENT, prior_exposure=2)
    ev, _, _ = answer_event(seen, {"move": "e4"}, key="k",
                            attempt_number=1, hint_level=0, revealed=False)
    assert ev["declared_mode"] == EvidenceMode.INDEPENDENT
    assert ev["mode"] == EvidenceMode.DIAGNOSTIC_REPLAY
    assert ev["prior_exposure"] == 2 and ev["is_novel"] is False


def test_only_a_transfer_item_can_evidence_real_game_transfer():
    t = item(mode=EvidenceMode.TRANSFER)
    assert t.effective_mode() == EvidenceMode.TRANSFER
    assert mode_supports(EvidenceMode.TRANSFER, Dimension.REAL_GAME_TRANSFER)
    assert not mode_supports(EvidenceMode.INDEPENDENT,
                             Dimension.REAL_GAME_TRANSFER)
    assert not mode_supports(EvidenceMode.DIAGNOSTIC_REPLAY,
                             Dimension.REAL_GAME_TRANSFER)


def test_replay_evidence_does_not_leak_into_an_independence_claim():
    evs = [{"event_type": "item_offered", "canonical_ids": ["CG-23-08"]},
           _answer("2026-12-01", mode=EvidenceMode.DIAGNOSTIC_REPLAY),
           _answer("2026-12-02", mode=EvidenceMode.DIAGNOSTIC_REPLAY)]
    p = profile("CG-23-08", "u1", [_session(evs)])
    assert p[Dimension.INDEPENDENT_RECOGNITION].state == Proficiency.UNEVIDENCED
    assert p[Dimension.PROMPTED_RECOGNITION].state == Proficiency.EMERGING \
        or p[Dimension.PROMPTED_RECOGNITION].observations == 2


def test_one_answer_tagged_with_two_ids_is_one_observation_for_each():
    """Shared evidence must stay traceable and must not be double-counted."""
    shared = _answer("2026-12-01", ids=("CG-23-08", "CG-23-04"),
                     key="shared-1")
    s = _session([{"event_type": "item_offered",
                   "canonical_ids": ["CG-23-08", "CG-23-04"]}, shared])
    a = observations_for("CG-23-08", [s])
    b = observations_for("CG-23-04", [s])
    assert len(a) == 1 and len(b) == 1
    # Traceable: each knows it was shared.
    assert set(a[0]["shared_with"]) == {"CG-23-08", "CG-23-04"}
    assert a[0]["evidence_key"] == b[0]["evidence_key"] == "shared-1"
    # And it is NOT two observations for either row.
    assert not initial_positive_evidence("CG-23-08", [s])


def test_a_replayed_event_cannot_inflate_a_count():
    dup = _answer("2026-12-01", key="same-key")
    s = _session([{"event_type": "item_offered",
                   "canonical_ids": ["CG-23-08"]}, dup, dict(dup)])
    assert len(observations_for("CG-23-08", [s])) == 1


def test_assisted_answers_are_not_observations_at_all():
    s = _session([{"event_type": "item_offered",
                   "canonical_ids": ["CG-23-08"]},
                  _answer("2026-12-01", eligible=False)])
    assert observations_for("CG-23-08", [s]) == []


# ----------------------------------------- the catalogue actually lines up
def test_every_assessment_bound_row_is_served_by_this_engine():
    """The 37 must have ONE interface, so each must be readable here."""
    from data.detector_requirements import REQUIREMENTS
    bound = [r.detector_id for r in REQUIREMENTS
             if r.blocker.startswith("AS:")]
    assert len(bound) == 37, len(bound)
    for did in bound:
        e = evidence_from_events(did, "u1", [])
        assert e.detector_id == did
        assert e.kind in ("construct", "process")
        assert not e.available        # nothing offered yet, stated as such
    # And the split is exactly the CG-23 family.
    assert {d for d in bound if d.startswith("CG-23-")} == set(
        d for d in bound if d in PROCESS_ROWS)
