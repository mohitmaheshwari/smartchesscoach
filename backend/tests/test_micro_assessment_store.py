"""Behavioural tests for the assessment write path.

These replace a test that searched the source for the word "feedback".
The 2026-12-03 review was right that the grep proved nothing: a comment
mentioning feedback would trip it and a variable named `fb` would evade
it. The guarantee belongs in the write path, so these drive the write
path.

What is proved here, each against a real sequence of calls:

  * correctness, explanations, solutions and hints are not revealed
    before the response has been persisted;
  * the first attempt is immutable;
  * duplicate submissions are idempotent;
  * retries append and cannot rewrite the first attempt;
  * an interrupted write yields no feedback and no evidence;
  * concurrent requests cannot both win;
  * the solution cannot be read early out of public state.

The db is a small in-process stand-in that implements the two
operations the store uses, including the compare-and-set filter, so the
concurrency and lost-update cases are genuine rather than mocked away.
"""
from __future__ import annotations

import asyncio
import copy
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from data.assessment_row_contracts import EvidenceMode              # noqa: E402
from services.micro_assessment import (                             # noqa: E402
    AssessmentItem, ItemForm, LESSON_TYPE, observations_for,
)
from services import micro_assessment_store as store                # noqa: E402

START = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"


# --------------------------------------------------------------- the db
class _Result:
    def __init__(self, modified_count):
        self.modified_count = modified_count


class FakeCollection:
    """Enough Mongo to be honest about ordering and lost updates."""

    def __init__(self):
        self.docs = []
        self.update_calls = 0
        self.fail_next_update = False
        self.on_before_update = None

    async def insert_one(self, doc):
        self.docs.append(copy.deepcopy(doc))
        return _Result(1)

    async def find_one(self, flt):
        for d in self.docs:
            if all(d.get(k) == v for k, v in flt.items()):
                return copy.deepcopy(d)
        return None

    async def update_one(self, flt, update):
        self.update_calls += 1
        if self.on_before_update:
            cb, self.on_before_update = self.on_before_update, None
            await cb()
        if self.fail_next_update:
            self.fail_next_update = False
            return _Result(0)          # a write that did not land
        for d in self.docs:
            if not all(d.get(k) == v for k, v in flt.items()):
                continue               # version moved: compare-and-set fails
            for dotted, value in (update.get("$set") or {}).items():
                target, parts = d, dotted.split(".")
                for p in parts[:-1]:
                    target = target.setdefault(p, {})
                target[parts[-1]] = copy.deepcopy(value)
            for dotted, value in (update.get("$push") or {}).items():
                d.setdefault(dotted, []).append(copy.deepcopy(value))
            return _Result(1)
        return _Result(0)


class FakeDb:
    def __init__(self):
        self.col = FakeCollection()

    def __getitem__(self, name):
        assert name == store.COLLECTION
        return self.col


def _item(item_id="i1", answers=("e2e4",), hints=("Look at the centre.",),
          **kw):
    fields = dict(
        item_id=item_id, purpose="one-move tactic",
        canonical_ids=("CG-23-08",), form=ItemForm.MOVE, fen=START,
        answers=tuple(answers), verified_by="engine depth 18",
        denominator_unit="one position with exactly one winning move",
        limitations="an exercise shows capability, not game behaviour",
        prompt="Find the move.", hints=tuple(hints),
        feedback_correct="Yes - that wins a piece.",
        feedback_wrong="Not that one.",
        mode=EvidenceMode.INDEPENDENT,
    )
    fields.update(kw)
    return AssessmentItem(**fields)


async def _start(db, items=None):
    return await store.start(db, "u1", items or [_item()],
                             cohort="academy", entry_point="home",
                             session_id="s1")


def run(coro):
    return asyncio.run(coro)


# ----------------------------------------- nothing leaks before answering
def test_public_state_before_answering_holds_no_solution_or_hint():
    async def go():
        db = FakeDb()
        pub = await _start(db)
        assert "solution" not in pub["item"]
        assert pub["item"]["hints_shown"] == []
        assert pub["item"]["hint_count"] == 1
        blob = repr(pub)
        assert "e2e4" not in blob, "the answer is reachable from public state"
        return pub
    pub = run(go())
    assert pub["item"]["attempts"] == 0


def test_resuming_mid_session_still_holds_no_solution():
    async def go():
        db = FakeDb()
        await _start(db)
        got = await store.resume(db, "u1", "s1")
        assert "e2e4" not in repr(got)
        assert "solution" not in got["item"]
    run(go())


def test_the_solution_appears_only_after_a_recorded_reveal():
    async def go():
        db = FakeDb()
        await _start(db)
        before = await store.resume(db, "u1", "s1")
        assert "solution" not in before["item"]

        out = await store.reveal(db, "u1", "s1", item_id="i1",
                                 interaction_id="r1")
        assert out["outcome"] == store.Outcome.OK
        assert out["solution"] == ["e2e4"]
        assert out["evidence_recorded"] is False

        after = await store.resume(db, "u1", "s1")
        assert after["item"]["solution"] == ["e2e4"]
        # And the reveal is on the record, disqualifying the evidence.
        doc = await db.col.find_one({"session_id": "s1"})
        kinds = [e["event_type"] for e in doc["events"]]
        assert "item_revealed" in kinds
    run(go())


def test_a_reveal_whose_write_fails_does_not_show_the_solution():
    """Otherwise a player collects solutions that never cost him evidence."""
    async def go():
        db = FakeDb()
        await _start(db)
        db.col.fail_next_update = True
        out = await store.reveal(db, "u1", "s1", item_id="i1",
                                 interaction_id="r1")
        assert out["outcome"] == store.Outcome.RETRY
        assert "solution" not in out
        doc = await db.col.find_one({"session_id": "s1"})
        assert [e["event_type"] for e in doc["events"]].count(
            "item_revealed") == 0
    run(go())


def test_a_hint_whose_write_fails_is_not_shown():
    async def go():
        db = FakeDb()
        await _start(db)
        db.col.fail_next_update = True
        out = await store.request_hint(db, "u1", "s1", item_id="i1",
                                       interaction_id="h1")
        assert out["outcome"] == store.Outcome.RETRY
        assert "hint" not in out
    run(go())


def test_hints_shown_are_only_the_ones_asked_for():
    async def go():
        db = FakeDb()
        await _start(db, [_item(hints=("first", "second"))])
        out = await store.request_hint(db, "u1", "s1", item_id="i1",
                                       interaction_id="h1")
        assert out["hint"] == "first"
        pub = await store.resume(db, "u1", "s1")
        assert pub["item"]["hints_shown"] == ["first"]
        assert "second" not in repr(pub)
    run(go())


# ------------------------------------- no feedback without a committed write
def test_an_interrupted_write_returns_no_correctness_and_no_evidence():
    async def go():
        db = FakeDb()
        await _start(db)
        db.col.fail_next_update = True
        out = await store.submit(db, "u1", "s1", item_id="i1",
                                 response={"move": "e4"},
                                 interaction_id="a1")
        assert out["outcome"] == store.Outcome.RETRY
        for leaked in ("correct", "feedback", "solution"):
            assert leaked not in out, "%s leaked on a failed write" % leaked
        doc = await db.col.find_one({"session_id": "s1"})
        assert [e["event_type"] for e in doc["events"]].count(
            "answer_submitted") == 0
        assert observations_for("CG-23-08", [doc]) == []
    run(go())


def test_a_committed_answer_returns_feedback_and_records_evidence():
    async def go():
        db = FakeDb()
        await _start(db)
        out = await store.submit(db, "u1", "s1", item_id="i1",
                                 response={"move": "e4", "confidence": 2,
                                           "reasoning": "it forks",
                                           "active_ms": 3100},
                                 interaction_id="a1")
        assert out["outcome"] == store.Outcome.OK
        assert out["correct"] is True
        assert out["feedback"] == "Yes - that wins a piece."
        assert out["evidence_recorded"] is True

        doc = await db.col.find_one({"session_id": "s1"})
        ev = [e for e in doc["events"]
              if e["event_type"] == "answer_submitted"][0]
        # Reasoning and confidence are captured WITH the answer.
        assert ev["confidence"] == 2
        assert ev["reasoning"] == "it forks"
        assert ev["active_ms"] == 3100
        assert ev["evidence_eligible"] is True
        assert len(observations_for("CG-23-08", [doc])) == 1
    run(go())


def test_reasoning_and_confidence_survive_a_wrong_answer():
    async def go():
        db = FakeDb()
        await _start(db)
        out = await store.submit(db, "u1", "s1", item_id="i1",
                                 response={"move": "d4", "confidence": 1,
                                           "reasoning": "guessing"},
                                 interaction_id="a1")
        assert out["correct"] is False and out["outcome"] == store.Outcome.OK
        doc = await db.col.find_one({"session_id": "s1"})
        ev = [e for e in doc["events"]
              if e["event_type"] == "answer_submitted"][0]
        assert ev["reasoning"] == "guessing" and ev["confidence"] == 1
        # A wrong first unaided answer IS evidence -- of the failure.
        assert ev["evidence_eligible"] is True
        assert observations_for("CG-23-08", [doc])[0]["correct"] is False
    run(go())


# --------------------------------------------------- duplicates and retries
def test_a_duplicate_submission_replays_the_reply_and_writes_nothing():
    async def go():
        db = FakeDb()
        await _start(db)
        first = await store.submit(db, "u1", "s1", item_id="i1",
                                   response={"move": "e4"},
                                   interaction_id="a1")
        writes = db.col.update_calls
        again = await store.submit(db, "u1", "s1", item_id="i1",
                                   response={"move": "e4"},
                                   interaction_id="a1")
        assert again["outcome"] == store.Outcome.DUPLICATE
        assert again["correct"] == first["correct"]
        assert db.col.update_calls == writes, "a duplicate wrote again"
        doc = await db.col.find_one({"session_id": "s1"})
        assert len(observations_for("CG-23-08", [doc])) == 1
    run(go())


def test_a_duplicate_cannot_change_the_answer_it_replays():
    """Same interaction id, different move: the original stands."""
    async def go():
        db = FakeDb()
        await _start(db)
        await store.submit(db, "u1", "s1", item_id="i1",
                           response={"move": "d4"}, interaction_id="a1")
        sneaky = await store.submit(db, "u1", "s1", item_id="i1",
                                    response={"move": "e4"},
                                    interaction_id="a1")
        assert sneaky["outcome"] == store.Outcome.DUPLICATE
        assert sneaky["correct"] is False, "a replay rewrote the result"
    run(go())


def test_a_retry_appends_and_leaves_the_first_attempt_immutable():
    async def go():
        db = FakeDb()
        await _start(db)
        await store.submit(db, "u1", "s1", item_id="i1",
                           response={"move": "d4"}, interaction_id="a1")
        doc = await db.col.find_one({"session_id": "s1"})
        first = copy.deepcopy(doc["item_states"]["i1"]["first_attempt"])
        assert first["result"] == "wrong"

        second = await store.submit(db, "u1", "s1", item_id="i1",
                                    response={"move": "e4"},
                                    interaction_id="a2")
        assert second["outcome"] == store.Outcome.OK
        assert second["correct"] is True
        assert second["attempt_number"] == 2
        assert second["evidence_recorded"] is False, (
            "a second attempt must not be evidence")

        doc = await db.col.find_one({"session_id": "s1"})
        assert doc["item_states"]["i1"]["first_attempt"] == first, (
            "the first attempt was rewritten by a retry")
        # Exactly one observation, and it is the failure.
        obs = observations_for("CG-23-08", [doc])
        assert len(obs) == 1 and obs[0]["correct"] is False
    run(go())


def test_a_hint_after_a_first_unaided_attempt_does_not_erase_the_evidence():
    async def go():
        db = FakeDb()
        await _start(db)
        await store.submit(db, "u1", "s1", item_id="i1",
                           response={"move": "d4"}, interaction_id="a1")
        await store.request_hint(db, "u1", "s1", item_id="i1",
                                 interaction_id="h1")
        doc = await db.col.find_one({"session_id": "s1"})
        assert doc["item_states"]["i1"]["first_attempt"]["evidence_eligible"]
        assert len(observations_for("CG-23-08", [doc])) == 1
    run(go())


def test_a_hint_before_any_attempt_disqualifies_the_answer():
    async def go():
        db = FakeDb()
        await _start(db)
        await store.request_hint(db, "u1", "s1", item_id="i1",
                                 interaction_id="h1")
        out = await store.submit(db, "u1", "s1", item_id="i1",
                                 response={"move": "e4"},
                                 interaction_id="a1")
        assert out["correct"] is True
        assert out["evidence_recorded"] is False
        doc = await db.col.find_one({"session_id": "s1"})
        assert observations_for("CG-23-08", [doc]) == []
    run(go())


# ------------------------------------------------------------ concurrency
def test_a_lost_update_loses_cleanly_and_reveals_nothing():
    """Two writers that both read version 1: the second must not commit.

    An earlier version of this test used asyncio.gather and asserted a
    race. It did not get one -- the stand-in db has no await point
    between its read and its write, so the two calls ran to completion
    one after the other, which is a RETRY of a different interaction and
    correctly succeeds twice. A lost update has to be constructed, so
    here the second writer commits inside the first one's write window.
    """
    async def go():
        db = FakeDb()
        await _start(db, [_item(), _item(item_id="i2")])

        async def other_writer_commits_first():
            out = await store.submit(db, "u1", "s1", item_id="i1",
                                     response={"move": "e4"},
                                     interaction_id="b1")
            assert out["outcome"] == store.Outcome.OK

        db.col.on_before_update = other_writer_commits_first
        late = await store.submit(db, "u1", "s1", item_id="i1",
                                  response={"move": "e4"},
                                  interaction_id="a1")

        assert late["outcome"] == store.Outcome.RETRY, late
        for leaked in ("correct", "feedback", "solution"):
            assert leaked not in late, "%s leaked to the losing writer" % leaked

        doc = await db.col.find_one({"session_id": "s1"})
        # Exactly one answer landed, so exactly one observation exists.
        assert [e["event_type"] for e in doc["events"]].count(
            "answer_submitted") == 1
        assert len(observations_for("CG-23-08", [doc])) == 1
    run(go())


def test_sequential_submissions_with_different_ids_are_attempts_not_races():
    """The case the broken test above was actually exercising."""
    async def go():
        db = FakeDb()
        await _start(db, [_item(), _item(item_id="i2")])
        a = await store.submit(db, "u1", "s1", item_id="i1",
                               response={"move": "d4"}, interaction_id="a1")
        b = await store.submit(db, "u1", "s1", item_id="i1",
                               response={"move": "e4"}, interaction_id="b1")
        assert a["outcome"] == b["outcome"] == store.Outcome.OK
        assert a["attempt_number"] == 1 and b["attempt_number"] == 2
        assert a["evidence_recorded"] is True
        assert b["evidence_recorded"] is False
        doc = await db.col.find_one({"session_id": "s1"})
        obs = observations_for("CG-23-08", [doc])
        assert len(obs) == 1 and obs[0]["correct"] is False
    run(go())


def test_a_writer_that_lost_the_race_to_the_same_id_sees_a_duplicate():
    """The interaction landed, just not from this call. Replay, not retry."""
    async def go():
        db = FakeDb()
        await _start(db)

        async def commit_same_id():
            # A second caller commits interaction a1 between this
            # call's read and its write.
            await store.submit(db, "u1", "s1", item_id="i1",
                               response={"move": "e4"},
                               interaction_id="a1")

        db.col.on_before_update = commit_same_id
        out = await store.submit(db, "u1", "s1", item_id="i1",
                                 response={"move": "e4"},
                                 interaction_id="a1")
        assert out["outcome"] == store.Outcome.DUPLICATE
        doc = await db.col.find_one({"session_id": "s1"})
        assert len(observations_for("CG-23-08", [doc])) == 1
    run(go())


# ------------------------------------------------------- skip and resume
def test_skipping_advances_without_evidence_and_is_not_a_completion():
    async def go():
        db = FakeDb()
        await _start(db)
        out = await store.skip(db, "u1", "s1", item_id="i1",
                               interaction_id="s-1", reason="too hard")
        assert out["outcome"] == store.Outcome.OK
        assert out["evidence_recorded"] is False
        doc = await db.col.find_one({"session_id": "s1"})
        assert doc["status"] == "skipped_out", "a skip became a completion"
        assert observations_for("CG-23-08", [doc]) == []
        kinds = [e["event_type"] for e in doc["events"]]
        assert "item_skipped" in kinds
    run(go())


def test_finishing_every_item_marks_the_session_completed():
    async def go():
        db = FakeDb()
        await _start(db)
        out = await store.submit(db, "u1", "s1", item_id="i1",
                                 response={"move": "e4"},
                                 interaction_id="a1")
        assert out["complete"] is True
        doc = await db.col.find_one({"session_id": "s1"})
        assert doc["status"] == "completed"
    run(go())


def test_an_unknown_item_or_session_is_rejected_without_a_write():
    async def go():
        db = FakeDb()
        await _start(db)
        writes = db.col.update_calls
        bad_item = await store.submit(db, "u1", "s1", item_id="nope",
                                      response={"move": "e4"},
                                      interaction_id="x1")
        bad_session = await store.submit(db, "u1", "nope", item_id="i1",
                                         response={"move": "e4"},
                                         interaction_id="x2")
        other_user = await store.submit(db, "u2", "s1", item_id="i1",
                                        response={"move": "e4"},
                                        interaction_id="x3")
        for out in (bad_item, bad_session, other_user):
            assert out["outcome"] == store.Outcome.REJECTED
            assert "correct" not in out
        assert db.col.update_calls == writes
    run(go())
