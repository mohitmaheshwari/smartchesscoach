"""A student's answer reaches the coach's memory and changes the next decision.

Milestone 1, Step 3, part M (Mohit, 16 Dec). "Find the better move" in Game
Review is filed under the idea the move missed, with its evidence level, by
the curriculum's own rule: one right answer is practice; only the third fresh
right answer with no help makes the idea known. The coach's next method
(coaching_relationship._method_for, what next-conversation uses) then differs
after right answers and after wrong ones.
"""
from datetime import timedelta

import pytest

from services import answer_memory as am
from services import coaching_relationship as cr
from tests.test_coaching_relationship_read import T0, UID, _DB

FEN = "r1bqr1k1/ppp2ppp/2nb1n2/3Np3/2PP4/P2BPN2/1P1B1PPP/R2Q1RK1 b - - 0 10"


def _db_with_moves(n, motif="fork"):
    db = _DB()
    for i in range(n):
        db.move_observations.docs.append({
            "user_id": UID, "game_id": f"g{i}", "move_number": 10 + i, "color": "white",
            "fen_before": f"{FEN}#{i}",
            "tactic_tags": [{"kind": "missed", "motif": motif}, {"kind": "allowed", "motif": "pin"}],
        })
    return db


async def _answer(db, i, correct, assistance="not_measured", tries=1, at=None, asked_first=True):
    pid = f"g{i}_m{10 + i}"
    for _ in range(tries):
        db.puzzle_attempts.docs.append({"user_id": UID, "puzzle_id": pid})
    attempt = {"puzzle_id": pid, "correct": correct, "at": at or T0 + timedelta(minutes=i),
               "measurement": {"assistance": assistance}}
    return await am.find_answered(db, UID, attempt, {"fen": f"{FEN}#{i}", "pattern_type": "missed_tactic"},
                                  asked_first=asked_first)


def _topic(db, key):
    return next((d for d in db.coaching_topics.docs if d["topic_key"] == key), None)


def test_evidence_levels():
    assert am.evidence_level(True, "none") == am.RIGHT_ALONE
    assert am.evidence_level(True, "hint") == am.RIGHT_WITH_HELP
    assert am.evidence_level(True, "not_measured") == am.RIGHT_UNMEASURED
    assert am.evidence_level(True, None) == am.RIGHT_UNMEASURED
    assert am.evidence_level(False, "none") == am.WRONG
    assert am.evidence_level(None, "none") == am.COMPLETED


@pytest.mark.asyncio
async def test_find_answer_is_filed_under_the_missed_idea_with_its_level():
    db = _db_with_moves(1)
    out = await _answer(db, 0, True)
    assert out == {"lesson:theme:fork": ["introduced", "practised_with_help"]}
    doc = _topic(db, "lesson:theme:fork")
    assert [e["answer"] for e in doc["events"]] == ["right_alone", "right_alone"]
    assert {e["ref"]["kind"] for e in doc["events"]} == {"solve_attempt"}
    # The pin tag was ALLOWED, not missed: nothing is filed under pin.
    assert _topic(db, "lesson:theme:pin") is None


@pytest.mark.asyncio
async def test_one_right_answer_is_practice_three_fresh_ones_make_it_known():
    db = _db_with_moves(3)
    steps = [await _answer(db, i, True) for i in range(3)]
    assert steps[0]["lesson:theme:fork"] == ["introduced", "practised_with_help"]
    assert steps[1]["lesson:theme:fork"] == ["practised_with_help"]
    assert steps[2]["lesson:theme:fork"] == ["shown_independently"]


@pytest.mark.asyncio
async def test_review_practice_answers_never_make_an_idea_known():
    """The review's own practice sends no asked_first and shows the answer
    card: its answers keep the stored help state, not measured."""
    db = _db_with_moves(3)
    for i in range(3):
        await _answer(db, i, True, asked_first=False)
    doc = _topic(db, "lesson:theme:fork")
    assert {e["answer"] for e in doc["events"]} == {"right_unmeasured"}
    assert not any(e["type"] in cr.KNOWS_EVENTS for e in doc["events"])


@pytest.mark.asyncio
async def test_a_retry_is_practice_with_help():
    db = _db_with_moves(1)
    out = await _answer(db, 0, True, tries=2)
    assert out["lesson:theme:fork"] == ["introduced", "practised_with_help"]
    assert {e["answer"] for e in _topic(db, "lesson:theme:fork")["events"]} == {"right_with_help"}


@pytest.mark.asyncio
async def test_a_move_with_no_missed_tactic_is_still_remembered():
    db = _DB()
    db.move_observations.docs.append({"user_id": UID, "game_id": "g0", "move_number": 10,
                                      "fen_before": f"{FEN}#0", "tactic_tags": []})
    out = await _answer(db, 0, False)
    assert out == {"missed_tactic": ["introduced", "practised_with_help"]}
    assert _topic(db, "missed_tactic")["events"][-1]["answer"] == "wrong"


@pytest.mark.asyncio
async def test_the_next_decision_differs_after_right_and_after_wrong():
    """The coach's next method for the game topic: a student who found three
    forks alone and still misses them in games is shown own-game positions
    (knows it, does not apply it); one who got them wrong is taught the idea."""
    right, wrong = _db_with_moves(3), _db_with_moves(3)
    for i in range(3):
        await _answer(right, i, True)
        await _answer(wrong, i, False)
    assert cr._method_for("missed_tactic", right.coaching_topics.docs, game_missed=2) == "own_game_positions"
    assert cr._method_for("missed_tactic", wrong.coaching_topics.docs, game_missed=2) == "explain_idea"


def test_game_review_answers_reach_the_writer_once(monkeypatch):
    """The route's service calls find_answered for a NEW Game Review answer
    only: not for a duplicate submission, not for other contexts."""
    import asyncio

    from services import verified_puzzle_attempt_service as attempt_service
    from tests.test_complete_coaching_phase2_evidence import _Db, _fixed_rating, _specific_puzzle

    calls = []

    async def spy(db, user_id, attempt, puzzle, asked_first=False):
        calls.append((user_id, attempt["puzzle_id"], attempt["correct"], asked_first))
        return {}

    monkeypatch.setattr(attempt_service, "_rating_snapshot", _fixed_rating)
    monkeypatch.setattr(am, "find_answered", spy)
    db, puzzle = _Db(), _specific_puzzle()

    def send(context, submission, asked_first=False):
        return asyncio.run(attempt_service.record_verified_puzzle_attempt(
            db, user_id="user-1", puzzle_id="game-1_m1", puzzle=puzzle, played_uci="e2e4",
            attempt_context=context, submission_id=submission, asked_first=asked_first))

    send("game_review", "11111111-1111-4111-8111-111111111111", asked_first=True)
    send("game_review", "11111111-1111-4111-8111-111111111111")      # the same submission again
    send("training", "22222222-2222-4222-8222-222222222222")
    assert calls == [("user-1", "game-1_m1", True, True)]


@pytest.mark.asyncio
async def test_the_find_panel_first_guess_is_alone_by_construction():
    """FindFirst shows no answer before the guess, so its first guess is
    right_alone (or wrong) even though the stored help state says not measured."""
    db = _db_with_moves(1)
    await _answer(db, 0, True, assistance="not_measured", asked_first=True)
    assert {e["answer"] for e in _topic(db, "lesson:theme:fork")["events"]} == {"right_alone"}


def test_the_route_accepts_asked_first():
    from routes.lab import MoveEvaluationRequest

    assert MoveEvaluationRequest(puzzle_id="g_m1", user_move="e2e4").asked_first is False
    assert MoveEvaluationRequest(puzzle_id="g_m1", user_move="e2e4", asked_first=True).asked_first is True
