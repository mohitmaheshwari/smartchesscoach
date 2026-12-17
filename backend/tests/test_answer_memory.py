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
from tests.test_coaching_relationship_read import T0, UID, _DB, _Coll


class _InsertColl(_Coll):
    async def insert_one(self, doc):
        self.docs.append(dict(doc))


class _RouteDB(_DB):
    """The shared fake, plus insert_one, for the routes that insert."""
    def __getitem__(self, name):
        return self.setdefault(name, _InsertColl())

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
    # Tried and failed: a worked example, not the idea said again.
    assert cr._method_for("missed_tactic", wrong.coaching_topics.docs, game_missed=2) == "play_out_the_line"
    assert cr._method_for("missed_tactic", [], game_missed=2) == "explain_idea"


def test_game_review_answers_reach_the_writer_once(monkeypatch):
    """The route's service calls find_answered for a NEW Game Review answer
    only: not for a duplicate submission, not for other contexts."""
    import asyncio

    from services import verified_puzzle_attempt_service as attempt_service
    from tests.test_complete_coaching_phase2_evidence import _Db, _fixed_rating, _specific_puzzle

    calls = []

    async def spy(db, user_id, attempt, puzzle, asked_first=False, hint_used=False):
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


# ---------------------------------------------------------------- piece 2: Develop
@pytest.mark.asyncio
async def test_a_calculation_line_is_right_only_when_found_and_sound():
    db = _DB()
    await am.calc_answered(db, UID, {"position_id": "g1:12", "found_the_idea": True, "sound_through": False,
                                     "created_at": T0})
    await am.calc_answered(db, UID, {"position_id": "g1:14", "found_the_idea": True, "sound_through": True,
                                     "created_at": T0 + timedelta(minutes=1)})
    doc = _topic(db, "calculation_depth")
    assert [e["answer"] for e in doc["events"]] == ["wrong", "wrong", "right_alone"]
    assert {e["surface"] for e in doc["events"]} == {"calculation_test"}


@pytest.mark.asyncio
async def test_three_sound_lines_make_calculation_shown_alone():
    db = _DB()
    for i in range(3):
        steps = await am.calc_answered(db, UID, {"position_id": f"g1:{10 + i}", "found_the_idea": True,
                                                 "sound_through": True, "created_at": T0 + timedelta(minutes=i)})
    assert steps == ["shown_independently"]


@pytest.mark.asyncio
async def test_probe_answers_go_to_their_task_topic_with_help_and_concepts():
    db = _DB()
    await am.probe_answered(db, UID, {"item_id": "r1", "task": "opponent_reply", "verdict": "correct",
                                      "hint_shown": False, "retry_index": 0, "row_ids": ["CG-05-02"]}, now=T0)
    await am.probe_answered(db, UID, {"item_id": "r2", "task": "opponent_reply", "verdict": "correct",
                                      "hint_shown": True, "retry_index": 0}, now=T0 + timedelta(minutes=1))
    await am.probe_answered(db, UID, {"item_id": "r1", "task": "opponent_reply", "verdict": "correct",
                                      "retry_index": 1}, now=T0 + timedelta(minutes=2))
    await am.probe_answered(db, UID, {"item_id": "c1", "task": "concept_discrimination", "verdict": "incorrect",
                                      "retry_index": 0}, now=T0)
    assert await am.probe_answered(db, UID, {"item_id": "s1", "task": "board_move", "verdict": "skipped"}) == []
    reply = _topic(db, "opponent_threats")
    assert [e["answer"] for e in reply["events"]] == ["right_alone", "right_alone", "right_with_help"]
    assert reply["concepts"] == ["CG-05-02"]
    assert _topic(db, "pattern_recognition")["events"][-1]["answer"] == "wrong"
    assert _topic(db, "calculation_depth") is None


def test_the_calculation_route_keeps_the_answer(monkeypatch):
    import asyncio
    import sys
    import types

    from routes import calculation_test as route

    db = _RouteDB()
    db.game_analyses.docs.append({"game_id": "g1", "stockfish_analysis": {"move_evaluations": [
        {"move_number": 12, "fen_before": FEN, "is_opponent_move": False}]}})

    class _Engine:
        engine = None

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    async def allow(db_, user, game_id):
        return None

    monkeypatch.setattr(route, "db", db)
    monkeypatch.setattr(route, "require_game_access", allow)
    monkeypatch.setattr(route, "grade_line", lambda fen, moves, engine, verdict=None:
                        {"found_the_idea": True, "sound_through": True})
    monkeypatch.setitem(sys.modules, "stockfish_service", types.SimpleNamespace(StockfishEngine=_Engine))
    user = types.SimpleNamespace(user_id=UID)
    asyncio.run(route.submit_line({"position_id": "g1:12", "moves": ["Nxd5"]}, user))
    assert len(db.calculation_test_attempts.docs) == 1
    assert _topic(db, "calculation_depth")["events"][-1]["answer"] == "right_alone"


def test_the_probe_route_keeps_the_answer(monkeypatch):
    import asyncio
    import types

    from routes import diagnostic as route
    from services import detector_probe

    db = _RouteDB()
    # answer_is_none: develop-title-matches (b8178d999) added it to ProbeItem
    # with a default of False and the route now reads it. The real item always
    # has it; this hand-built stub did not, which is the only thing the merge
    # broke here.
    item = types.SimpleNamespace(item_id="r1", row_ids=("CG-05-02",), task="opponent_reply",
                                 truth_source="test", accept=("e2e4",), answer_is_none=False,
                                 is_control=lambda: False)

    async def answered(user_id):
        return {"r1"}

    monkeypatch.setattr(route, "db", db)
    monkeypatch.setattr(route, "_probe_bank", lambda: {"r1": item})
    monkeypatch.setattr(route, "_answered_item_ids", answered)
    monkeypatch.setattr(detector_probe, "grade_attempt",
                        lambda it, at: types.SimpleNamespace(verdict="correct", counts_toward_numerator=True,
                                                             reason=""))
    request = route.ProbeAnswerRequest(item_id="r1", answer="e2e4")
    asyncio.run(route.answer_probe_item(request, types.SimpleNamespace(user_id=UID)))
    assert len(db.diagnostic_probe_attempts.docs) == 1
    assert _topic(db, "opponent_threats")["events"][-1]["answer"] == "right_alone"


# ---------------------------------------------------------------- piece 3: play from a position
START = "r1bqr1k1/ppp2ppp/2nb1n2/3Np3/2PP4/P2BPN2/1P1B1PPP/R2Q1RK1 b - - 0 10"


def _pwc_db(i=0):
    db = _DB()
    gid = f"src{i}"
    db.game_analyses.docs.append({"game_id": gid, "stockfish_analysis": {"move_evaluations": [
        {"move_number": 9, "fen_before": "other", "is_opponent_move": False, "best_move_uci": "a7a6"},
        {"move_number": 10, "fen_before": f"{START}#{i}", "is_opponent_move": True, "best_move_uci": "x"},
        {"move_number": 10, "fen_before": f"{START}#{i}", "is_opponent_move": False,
         "best_move_uci": "e5e4", "cognitive_gap": "missed_tactic"}]}})
    db.move_observations.docs.append({"user_id": UID, "game_id": gid, "move_number": 10,
                                      "fen_before": f"{START}#{i}",
                                      "tactic_tags": [{"kind": "missed", "motif": "fork"}]})
    return db


@pytest.fixture
def engine(monkeypatch):
    """The find page's engine rule, stubbed: {played move: as good as the answer?}."""
    says = {}
    calls = []

    def rule(fen, answer_uci, played_uci):
        calls.append(played_uci)
        return says.get(played_uci, False)

    monkeypatch.setattr(am, "_as_good_as_the_answer", rule)
    return says, calls


def _session(i=0, **over):
    s = {"practice_mode": True, "source_game_id": f"src{i}", "fen_history": [f"{START}#{i}"]}
    s.update(over)
    return s


@pytest.mark.asyncio
async def test_the_first_move_from_an_own_position_is_kept_as_assisted(engine):
    right, wrong = _pwc_db(), _pwc_db()
    assert await am.position_answered(right, UID, _session(), "e5e4", now=T0) == \
        {"lesson:theme:fork": ["introduced", "practised_with_help"]}
    await am.position_answered(wrong, UID, _session(), "d6c5", now=T0)
    r, w = _topic(right, "lesson:theme:fork"), _topic(wrong, "lesson:theme:fork")
    assert {e["answer"] for e in r["events"]} == {"right_with_help"}
    assert all(e["assisted"] is True for e in r["events"])
    assert {e["answer"] for e in w["events"]} == {"wrong"}
    assert {e["ref"]["kind"] for e in r["events"]} == {"pwc_session"}


@pytest.mark.asyncio
async def test_play_with_coach_never_makes_an_idea_known(engine):
    db = _DB()
    for i in range(3):
        src = _pwc_db(i)
        db.game_analyses.docs += src.game_analyses.docs
        db.move_observations.docs += src.move_observations.docs
        await am.position_answered(db, UID, _session(i), "e5e4", now=T0 + timedelta(minutes=i))
    doc = _topic(db, "lesson:theme:fork")
    assert not any(e["type"] in cr.KNOWS_EVENTS for e in doc["events"])


@pytest.mark.asyncio
async def test_not_an_own_position_says_nothing(engine):
    db = _pwc_db()
    assert await am.position_answered(db, UID, _session(practice_mode=False), "e5e4") == {}
    assert await am.position_answered(db, UID, _session(opening_practice={"key": "x"}), "e5e4") == {}
    assert await am.position_answered(db, UID, _session(fen_history=["not in the game"]), "e5e4") == {}
    assert db.coaching_topics.docs == []


# ---------------------------------------------------------------------------
# The routed endgame lesson (/endgames/:category/:lesson)
# ---------------------------------------------------------------------------
def _lesson_session(content_id="king_and_pawn/square_rule", skill="endgame_rule_of_square", kind="endgame"):
    return {"user_id": UID, "session_id": "s1",
            "descriptor": {"kind": kind, "id": content_id, "skill_id": skill}}


async def _lesson(db, i, correct=True, reason=None, measured=True, session=None, at=None):
    session = session or _lesson_session()
    item = {"item_id": f"{session['descriptor']['id']}:{i}"}
    return await am.lesson_answered(db, UID, session, item, correct=correct, reasoning_consistent=reason,
                                    measured=measured, now=at or T0 + timedelta(minutes=i))


@pytest.mark.asyncio
async def test_an_endgame_answer_is_kept_under_its_skill_with_help():
    db = _DB()
    assert await _lesson(db, 0) == ["introduced", "practised_with_help"]
    ev = _topic(db, "lesson:skill:endgame_rule_of_square")["events"][-1]
    assert ev["answer"] == am.RIGHT_WITH_HELP and ev["assisted"] is True
    assert ev["surface"] == am.LESSON_SURFACE and ev["ref"]["kind"] == "lesson"


@pytest.mark.asyncio
async def test_the_endgame_lesson_alone_never_makes_an_idea_known():
    # The page shows "The idea" above every position: always helped.
    db = _DB()
    for i in range(5):
        steps = await _lesson(db, i)
        assert "shown_independently" not in steps and "recalled" not in steps
    assert not cr.knows_idea("lesson:skill:endgame_rule_of_square", db.coaching_topics.docs)


@pytest.mark.asyncio
async def test_a_right_move_for_a_wrong_reason_is_wrong():
    db = _DB()
    await _lesson(db, 0, correct=True, reason=False)
    assert _topic(db, "lesson:skill:endgame_rule_of_square")["events"][-1]["answer"] == am.WRONG


@pytest.mark.asyncio
async def test_an_unchecked_move_and_other_lessons_write_nothing():
    db = _DB()
    assert await _lesson(db, 0, measured=False) == []
    assert await _lesson(db, 1, session=_lesson_session("london", "london_system", kind="opening")) == []
    assert db.coaching_topics.docs == []


@pytest.mark.asyncio
async def test_a_lesson_with_no_skill_is_still_remembered():
    db = _DB()
    session = _lesson_session("bishop_endgames/good_vs_bad_bishop", "bishop_endgames/good_vs_bad_bishop")
    assert await _lesson(db, 0, session=session)
    assert _topic(db, "lesson:endgame:bishop_endgames:good_vs_bad_bishop")


def test_the_endgame_lesson_answer_reaches_the_writer(monkeypatch):
    import asyncio
    from services.teaching_engine import PERSONALIZED_LESSON_TYPE, process_lesson_move, start_lesson
    from tests.test_personalized_teaching_engine import _DB as _LessonDB

    async def profile(*args, **kwargs):
        return {"mode": "diagnostic_required", "delivery": {}}

    calls = []

    async def spy(db, user_id, session, item, **kw):
        calls.append((user_id, item["item_id"], kw))
        return []

    monkeypatch.setattr("services.personal_teaching_profile.build_personal_teaching_profile", profile)
    monkeypatch.setattr(am, "lesson_answered", spy)
    db = _LessonDB()
    asyncio.run(start_lesson(db, "sq", "u1", PERSONALIZED_LESSON_TYPE,
                             {"content_kind": "endgame", "content_id": "king_and_pawn/square_rule"}))
    result = asyncio.run(process_lesson_move(db, "sq", "g6f5", interaction_id="sq-move"))
    assert result["correct"] is True
    assert calls == [("u1", "king_and_pawn/square_rule:0",
                      {"correct": True, "reasoning_consistent": None, "measured": True})]
    # The same answer sent again is a duplicate: not kept twice.
    asyncio.run(process_lesson_move(db, "sq", "g6f5", interaction_id="sq-move"))
    assert len(calls) == 1


# ---------------------------------------------------------------------------
# A find answer that is also an AI-lesson step (part L, lesson:ai:<need>)
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_a_find_answer_on_an_ai_lesson_step_is_kept_on_the_lesson_too(monkeypatch):
    import sys
    import types

    asked = []

    async def items(db, user_id, puzzle_id):
        asked.append(puzzle_id)
        if puzzle_id == "g0_m10":
            return [{"topic_key": "lesson:ai:convert_won_games", "item_id": "convert_won_games:g0:m10"}]
        return []

    monkeypatch.setitem(sys.modules, "services.ai_lessons",
                        types.SimpleNamespace(lesson_items_for_puzzle=items))
    db = _db_with_moves(2)
    out = await _answer(db, 0, True)
    assert "lesson:theme:fork" in out and "lesson:ai:convert_won_games" in out
    ev = _topic(db, "lesson:ai:convert_won_games")["events"][-1]
    assert ev["ref"] == {"kind": "lesson", "id": "convert_won_games:g0:m10"}
    # The lesson step was on screen, so this answer was helped, not alone.
    assert ev["answer"] == am.RIGHT_WITH_HELP and ev["surface"] == am.AI_LESSON_SURFACE
    # A position that is no lesson step touches no lesson.
    await _answer(db, 1, False)
    assert asked == ["g0_m10", "g1_m11"]
    assert [d["topic_key"] for d in db.coaching_topics.docs].count("lesson:ai:convert_won_games") == 1


@pytest.mark.asyncio
async def test_without_ai_lessons_in_the_build_find_answers_still_work(monkeypatch):
    import sys

    monkeypatch.setitem(sys.modules, "services.ai_lessons", None)   # import fails
    db = _db_with_moves(1)
    assert list(await _answer(db, 0, True)) == ["lesson:theme:fork"]


# ---------------------------------------------------------------------------
# Piece 3: the first move is graded as "Find the better move" grades it
# ---------------------------------------------------------------------------
async def _first_move(db, played, puzzle=None, monkeypatch=None):
    if monkeypatch is not None:
        async def resolve(db_, item, user_id=None):
            return puzzle
        monkeypatch.setattr("services.verified_puzzle_runtime.resolve_verified_puzzle", resolve)
    await am.position_answered(db, UID, _session(), played, now=T0)
    return _topic(db, "lesson:theme:fork")["events"][-1]["answer"]


@pytest.mark.asyncio
async def test_a_move_in_the_accepted_set_is_right_without_a_search(engine, monkeypatch):
    says, calls = engine
    puzzle = {"fen": f"{START}#0", "best_move_uci": "e5e4",
              "verified_admission": {"acceptable_moves_uci": ["e5e4", "c6d4"]}}
    assert await _first_move(_pwc_db(), "c6d4", puzzle, monkeypatch) == am.RIGHT_WITH_HELP
    assert calls == []


@pytest.mark.asyncio
async def test_a_move_the_engine_scores_as_good_is_right(engine):
    # Not the stored best move, but within 50 of it in one search: right, as on the find page.
    says, calls = engine
    says["f8e8"] = True
    db = _pwc_db()
    await am.position_answered(db, UID, _session(), "f8e8", now=T0)
    assert _topic(db, "lesson:theme:fork")["events"][-1]["answer"] == am.RIGHT_WITH_HELP
    assert calls == ["f8e8"]


@pytest.mark.asyncio
async def test_a_move_the_engine_scores_worse_is_wrong(engine):
    db = _pwc_db()
    await am.position_answered(db, UID, _session(), "d6c5", now=T0)
    assert _topic(db, "lesson:theme:fork")["events"][-1]["answer"] == am.WRONG


@pytest.mark.asyncio
async def test_no_engine_result_writes_nothing(engine):
    # No engine free (the rule says None): not graded, so not a "wrong" in memory.
    says, calls = engine
    says["d6c5"] = None
    db = _pwc_db()
    assert await am.position_answered(db, UID, _session(), "d6c5", now=T0) == {}
    assert db.coaching_topics.docs == [] and calls == ["d6c5"]


@pytest.mark.asyncio
async def test_the_engine_compares_with_the_find_pages_answer(engine, monkeypatch):
    seen = []

    def rule(fen, answer_uci, played_uci):
        seen.append(answer_uci)
        return True

    monkeypatch.setattr(am, "_as_good_as_the_answer", rule)
    puzzle = {"fen": f"{START}#0", "best_move_uci": "e5e4", "verified_admission": {}}
    assert await _first_move(_pwc_db(), "h7h6", puzzle, monkeypatch) == am.RIGHT_WITH_HELP
    assert seen == ["e5e4"]


@pytest.mark.asyncio
async def test_an_engine_check_that_does_not_finish_writes_nothing(monkeypatch):
    import time

    monkeypatch.setattr(am, "POSITION_GRADE_TIMEOUT_S", 0.05)
    monkeypatch.setattr(am, "_as_good_as_the_answer", lambda *a: time.sleep(0.3) or True)
    db = _pwc_db()
    assert await am.position_answered(db, UID, _session(), "d6c5", now=T0) == {}
    assert db.coaching_topics.docs == []


def test_one_move_from_an_own_position_through_the_route_is_one_assisted_event(monkeypatch, engine):
    """POST /move, the student's first move from their own position (the S04
    demo path): one assisted answer reaches the coach's memory, in the
    background, and the move itself is recorded as usual."""
    import asyncio

    import chess

    import routes.coach_play as route
    from tests.test_a_move_during_the_coachs_turn import _User

    fen = "r1bqkbnr/pppp1ppp/2n5/4p3/2B1P3/5N2/PPPP1PPP/RNBQK2R b KQkq - 3 3"
    mem = _pwc_db()
    ga = mem.game_analyses.docs[0]["stockfish_analysis"]["move_evaluations"]
    ga[2]["fen_before"] = fen
    ga[2]["best_move_uci"] = "g8f6"
    mem.move_observations.docs[0].update(fen_before=fen, user_id="u")   # the route's user
    session = {"session_id": "own-1", "user_id": "u", "status": "active", "user_color": "black",
               "user_rating": 1200, "action_revision": 0, "coach_move_pending": False,
               "current_fen": fen, "fen_history": [fen], "move_history": [],
               "practice_mode": True, "source_game_id": "src0"}

    class _Sessions:
        async def find_one(self, q, proj=None):
            return dict(session) if q.get("session_id") == "own-1" else None

        async def update_one(self, q, u, upsert=False):
            return type("W", (), {"modified_count": 1, "matched_count": 1})()

        async def find_one_and_update(self, *a, **k):
            return dict(session)

    mem.coach_sessions = _Sessions()

    async def appended(db, session_id, **kw):
        return True

    async def coach_replies(**kwargs):
        return None

    monkeypatch.setattr(route, "db", mem)
    monkeypatch.setattr(route, "_append_move_atomically", appended)
    monkeypatch.setattr(route, "_process_move_and_respond", coach_replies)

    async def go():
        resp = await route.make_coach_play_move({"session_id": "own-1", "move": "Nf6"}, _User())
        for _ in range(20):
            await asyncio.sleep(0)
        return resp

    resp = asyncio.run(go())
    assert resp["user_move_recorded"] is True
    doc = _topic(mem, "lesson:theme:fork")
    # One answer: a first answer writes "introduced" and what it proves.
    assert [e["type"] for e in doc["events"]] == ["introduced", "practised_with_help"]
    assert {e["answer"] for e in doc["events"]} == {am.RIGHT_WITH_HELP}
    assert all(e["assisted"] is True for e in doc["events"])
    assert {e["ref"]["id"] for e in doc["events"]} == {"src0_m10"}
    assert [d["topic_key"] for d in mem.coaching_topics.docs] == ["lesson:theme:fork"]


# ---------------------------------------------------------------------------
# A find-page miss that no engine checked is not kept (engine_checked False)
# ---------------------------------------------------------------------------
def _find_through_the_service(monkeypatch, played, engine_says, cp_loss=None):
    """POST practice-move's service with the REAL find_answered: which answers
    reach the writer? The engine rule is stubbed to say `engine_says`."""
    import asyncio

    from services import verified_puzzle_attempt_service as attempt_service
    from services import verified_puzzle_runtime as runtime
    from tests.test_complete_coaching_phase2_evidence import _Db, _fixed_rating, _specific_puzzle

    written, searched = [], []

    async def writer(db, user_id, topic, **kw):
        written.append((topic, kw["item_id"], kw["correct"]))
        return ["practised_with_help"]

    async def topics(*a, **k):
        return ["missed_tactic"]

    def rule(board, answer_uci, played_uci):
        searched.append(played_uci)
        return engine_says

    monkeypatch.setattr(attempt_service, "_rating_snapshot", _fixed_rating)
    monkeypatch.setattr(runtime, "_as_good_as_the_answer", rule)
    monkeypatch.setattr(am, "record_answer", writer)
    monkeypatch.setattr(am, "find_topics", topics)
    db = _Db()

    async def count_documents(query):
        docs = db.puzzle_attempts.documents.values()
        return sum(all(d.get(k) == v for k, v in query.items()) for d in docs)

    db.puzzle_attempts.count_documents = count_documents
    puzzle = _specific_puzzle()
    if cp_loss is not None:
        puzzle["cp_loss"] = cp_loss
    grade = asyncio.run(attempt_service.record_verified_puzzle_attempt(
        db, user_id="user-1", puzzle_id="game-1_m1", puzzle=puzzle, played_uci=played,
        attempt_context="game_review", submission_id="33333333-3333-4333-8333-333333333333",
        asked_first=True))
    return grade, written, searched


def _a_miss():
    import chess

    from tests.test_complete_coaching_phase2_evidence import FEN

    # Not the answer (e2e4) and not the move played in the game (a2a3).
    return next(m.uci() for m in chess.Board(FEN).legal_moves if m.uci() not in ("e2e4", "a2a3"))


def test_an_accepted_move_is_kept_without_an_engine(monkeypatch):
    grade, written, searched = _find_through_the_service(monkeypatch, "e2e4", None)
    assert grade["correct"] is True and grade["engine_checked"] is None
    assert searched == [] and written == [("missed_tactic", "game-1_m1", True)]


def test_a_miss_no_engine_checked_is_shown_wrong_but_not_kept(monkeypatch):
    miss = _a_miss()
    grade, written, searched = _find_through_the_service(monkeypatch, miss, None)
    assert grade["correct"] is False             # the screen is unchanged
    assert grade["engine_checked"] is False and searched == [miss]
    assert written == []


def test_a_miss_the_engine_checked_is_kept_as_wrong(monkeypatch):
    miss = _a_miss()
    grade, written, _ = _find_through_the_service(monkeypatch, miss, False)
    assert grade["correct"] is False and grade["engine_checked"] is True
    assert written == [("missed_tactic", "game-1_m1", False)]


# His own game move again, with no engine: the stored analysis already
# measured it (coordinator, 16 Dec, m5 D_progression 5.1). The fixture's game
# move is a2a3 (verified_admission.played_move_uci).
def test_his_own_game_move_again_is_kept_as_wrong_without_an_engine(monkeypatch):
    grade, written, searched = _find_through_the_service(monkeypatch, "a2a3", None, cp_loss=120)
    assert grade["correct"] is False and grade["engine_checked"] is False
    assert written == [("missed_tactic", "game-1_m1", False)]


def test_his_own_game_move_with_a_small_stored_loss_is_not_kept(monkeypatch):
    _, written, _ = _find_through_the_service(monkeypatch, "a2a3", None, cp_loss=30)
    assert written == []


def test_his_own_game_move_with_no_stored_loss_is_not_kept(monkeypatch):
    _, written, _ = _find_through_the_service(monkeypatch, "a2a3", None)
    assert written == []


def test_another_miss_with_his_game_move_on_file_is_still_not_kept(monkeypatch):
    _, written, _ = _find_through_the_service(monkeypatch, _a_miss(), None, cp_loss=120)
    assert written == []


def test_play_with_coach_grades_his_own_game_move_wrong_without_an_engine(monkeypatch):
    """The first move from his own position is graded like the find page:
    his game move again is wrong with no engine; any other miss is unknown."""
    import asyncio

    from services import verified_puzzle_runtime as runtime

    puzzle = {"fen": FEN, "cp_loss": 140,
              "verified_admission": {"played_move_uci": "d6h2", "acceptable_moves_uci": ["c6d4"]}}

    async def resolve(db, item, user_id=None):
        return puzzle

    monkeypatch.setattr(runtime, "resolve_verified_puzzle", resolve)
    monkeypatch.setattr(am, "_grade_with_engine", lambda *a: None)
    grade = lambda played: asyncio.run(am.grade_like_find(_DB(), UID, "g_m10", FEN, "c6d4", played))
    assert grade("d6h2") is False
    assert grade("a7a6") is None
    assert grade("c6d4") is True


# The calculation_depth label is only a default for unverified puzzles
# (m5 D_progression 5.2): it credits no topic from a find answer.
@pytest.mark.asyncio
async def test_the_calculation_default_label_credits_no_topic():
    db = _DB()
    db.move_observations.docs.append({"user_id": UID, "game_id": "g0", "move_number": 10,
                                      "fen_before": f"{FEN}#0", "tactic_tags": []})
    db.puzzle_attempts.docs.append({"user_id": UID, "puzzle_id": "g0_m10"})
    out = await am.find_answered(db, UID, {"puzzle_id": "g0_m10", "correct": True, "at": T0},
                                 {"fen": f"{FEN}#0", "pattern_type": "calculation_depth"}, asked_first=True)
    assert out == {}
    assert _topic(db, "calculation_depth") is None


@pytest.mark.asyncio
async def test_an_ai_lesson_answer_on_a_default_labelled_position_goes_to_the_lesson_only(monkeypatch):
    db = _DB()
    db.move_observations.docs.append({"user_id": UID, "game_id": "g0", "move_number": 10,
                                      "fen_before": f"{FEN}#0", "tactic_tags": []})
    db.puzzle_attempts.docs.append({"user_id": UID, "puzzle_id": "g0_m10"})

    async def steps(db_, user_id, puzzle_id):
        return [{"topic_key": "lesson:ai:cg-16-18", "item_id": "step-1"}]

    monkeypatch.setattr(am, "_ai_lesson_steps", steps)
    out = await am.find_answered(db, UID, {"puzzle_id": "g0_m10", "correct": True, "at": T0},
                                 {"fen": f"{FEN}#0", "pattern_type": "calculation_depth"}, asked_first=True)
    assert list(out) == ["lesson:ai:cg-16-18"]
    assert _topic(db, "calculation_depth") is None
    # A lesson step was on screen: helped, not alone.
    assert _topic(db, "lesson:ai:cg-16-18")["events"][-1]["answer"] == "right_with_help"


# ---------------------------------------------------------------------------
# Piece 5: what the coach says next differs after right and after wrong
# ---------------------------------------------------------------------------
from tests.test_coaching_relationship_read import stubs  # noqa: E402,F401  (fixture)


async def _find_answers_then_two_missed_forks(correct, stubs):
    """Three "find the better move" answers on missed forks of older games,
    through the real find_answered; then two new rated games where he misses
    a fork again; then GET /api/coach/next-conversation's own function."""
    from tests.test_coaching_relationship_diagnostic import _two_games_with_missed_forks

    db = _DB()
    for i in range(3):
        db.move_observations.docs.append({
            "user_id": UID, "game_id": f"old{i}", "move_number": 12, "color": "white",
            "fen_before": f"{FEN}#old{i}", "tactic_tags": [{"kind": "missed", "motif": "fork"}]})
        db.puzzle_attempts.docs.append({"user_id": UID, "puzzle_id": f"old{i}_m12"})
        await am.find_answered(db, UID, {"puzzle_id": f"old{i}_m12", "correct": correct,
                                         "at": T0 - timedelta(days=1, minutes=-i)},
                               {"fen": f"{FEN}#old{i}", "pattern_type": "missed_tactic"}, asked_first=True)
    return await _two_games_with_missed_forks(db, stubs)


@pytest.mark.asyncio
async def test_after_three_forks_found_alone_the_coach_asks_why_in_his_own_games(stubs):
    out = await _find_answers_then_two_missed_forks(True, stubs)
    assert out["pick"] == "teaching_moment" and out["topic"]["key"] == "missed_tactic"
    assert out["method"] == "own_game_positions"


@pytest.mark.asyncio
async def test_after_three_wrong_answers_the_coach_steps_back_to_a_worked_example(stubs):
    out = await _find_answers_then_two_missed_forks(False, stubs)
    assert out["pick"] == "teaching_moment" and out["topic"]["key"] == "missed_tactic"
    assert out["method"] == "play_out_the_line"


@pytest.mark.asyncio
async def test_with_no_answers_the_coach_explains_the_idea(stubs):
    from tests.test_coaching_relationship_diagnostic import _two_games_with_missed_forks

    out = await _two_games_with_missed_forks(_DB(), stubs)
    assert out["method"] == "explain_idea"


def test_two_wrong_answers_are_not_yet_a_step_back():
    topics = [{"topic_key": "lesson:theme:fork", "events": [
        {"type": "introduced", "answer": "wrong", "ref": {"kind": "solve_attempt", "id": "a_m1"}},
        {"type": "practised_with_help", "answer": "wrong", "ref": {"kind": "solve_attempt", "id": "a_m1"}},
        {"type": "practised_with_help", "answer": "wrong", "ref": {"kind": "solve_attempt", "id": "b_m2"}}]}]
    assert cr.wrong_answers("missed_tactic", topics) == 2
    assert cr._method_for("missed_tactic", topics, game_missed=2) == "explain_idea"


# ---------------------------------------------------------------------------
# Six answer histories, six states (Mohit, 16 Dec). Real answer events through
# record_answer; a non-fork topic (the rule of the square) and one fork topic.
# ---------------------------------------------------------------------------
SQUARE = "lesson:skill:endgame_rule_of_square"


async def _say(db, topic, n, correct, help_state="none", start=0, at=T0, surface=am.FIND_SURFACE):
    for i in range(start, start + n):
        await am.record_answer(db, UID, topic, item_id=f"pos{i}", correct=correct, help_state=help_state,
                               surface=surface, ref_kind="solve_attempt", now=at + timedelta(hours=i))


def _state(db, topic=SQUARE, **kw):
    return am.topic_learning_state(topic, db.coaching_topics.docs, **kw)


@pytest.mark.asyncio
async def test_row1_no_answers_establish_understanding():
    out = _state(_DB())
    assert out["state"] == am.NO_EVIDENCE and out["decision"] == "establish_understanding"


@pytest.mark.asyncio
async def test_row2_right_alone_three_times_a_harder_unseen_position():
    db = _DB()
    await _say(db, SQUARE, 3, True)
    out = _state(db)
    assert out["state"] == am.SOLID_ALONE and out["decision"] == "harder_unseen_position"
    ev = out["evidence"]
    assert ev["seen_items"] == ["pos0", "pos1", "pos2"]       # the AI step never serves these
    assert ev["last_right_alone_item"] == "pos2" and ev["look_back_due"]


@pytest.mark.asyncio
async def test_row3_right_with_help_the_same_idea_with_less_help():
    db = _DB()
    await _say(db, SQUARE, 2, True, help_state="idea_named", surface=am.LESSON_SURFACE)
    out = _state(db)
    assert out["state"] == am.WITH_HELP and out["decision"] == "same_idea_less_help"
    assert out["evidence"]["last_help_surface"] == am.LESSON_SURFACE


@pytest.mark.asyncio
async def test_row4_wrong_repeatedly_a_worked_example():
    db = _DB()
    await _say(db, SQUARE, 3, False)
    out = _state(db)
    assert out["state"] == am.STRUGGLING and out["decision"] == "worked_example"
    assert out["evidence"]["wrong_positions"] == 3


@pytest.mark.asyncio
async def test_row5_right_alone_then_wrong_revisit_the_idea():
    db = _DB()
    await _say(db, SQUARE, 3, True)
    await _say(db, SQUARE, 1, False, start=3, at=T0 + timedelta(days=2))
    out = _state(db)
    assert out["state"] == am.SLIPPED and out["decision"] == "revisit_idea"
    assert out["evidence"]["look_back_due"]                    # the curriculum's slip look back


def _fork_games(found, after=T0 + timedelta(days=1), rated=True, platform="lichess"):
    games, rows = [], []
    for i in range(found):
        gid = f"rg{i}"
        games.append({"user_id": UID, "game_id": gid, "platform": platform, "rated": rated,
                      "user_color": "white", "played_at_utc": after + timedelta(hours=i)})
        rows.append({"user_id": UID, "game_id": gid, "ply": 21, "color": "white",
                     "tactic_opportunity": {"fork": {"eligible": True, "fires": False}}})
    return games, rows


@pytest.mark.asyncio
async def test_row6_found_in_rated_games_move_on_and_check_later():
    db = _DB()
    await _say(db, "lesson:theme:fork", 3, True)
    games, rows = _fork_games(2)
    out = _state(db, "lesson:theme:fork", games=games, obs_rows=rows, game_topic="fork")
    assert out["state"] == am.USED_IN_GAMES and out["decision"] == "move_on_check_later"
    assert out["evidence"]["games_found"] == 2 and out["evidence"]["look_back_due"]


@pytest.mark.asyncio
async def test_row6_counts_only_rated_imported_games_after_learning():
    db = _DB()
    await _say(db, "lesson:theme:fork", 3, True)
    for games, rows in (_fork_games(2, platform="coach"), _fork_games(2, rated=False),
                        _fork_games(2, after=T0 - timedelta(days=1))):
        out = _state(db, "lesson:theme:fork", games=games, obs_rows=rows, game_topic="fork")
        assert out["state"] == am.SOLID_ALONE and out["evidence"]["games_found"] == 0


@pytest.mark.asyncio
async def test_recency_wrong_after_use_in_games_is_a_slip():
    db = _DB()
    await _say(db, "lesson:theme:fork", 3, True)
    await _say(db, "lesson:theme:fork", 1, False, start=3, at=T0 + timedelta(days=3))
    games, rows = _fork_games(2)
    out = _state(db, "lesson:theme:fork", games=games, obs_rows=rows, game_topic="fork")
    assert out["state"] == am.SLIPPED


@pytest.mark.asyncio
async def test_the_six_histories_give_six_different_decisions():
    decisions = set()
    for history in range(6):
        db = _DB()
        kw = {}
        topic = SQUARE if history < 5 else "lesson:theme:fork"
        if history == 1:
            await _say(db, topic, 3, True)
        elif history == 2:
            await _say(db, topic, 2, True, help_state="hint")
        elif history == 3:
            await _say(db, topic, 3, False)
        elif history == 4:
            await _say(db, topic, 3, True)
            await _say(db, topic, 1, False, start=3, at=T0 + timedelta(days=2))
        elif history == 5:
            await _say(db, topic, 3, True)
            games, rows = _fork_games(2)
            kw = dict(games=games, obs_rows=rows, game_topic="fork")
        decisions.add(_state(db, topic, **kw)["decision"])
    assert len(decisions) == 6


@pytest.mark.asyncio
async def test_the_day_card_and_the_coach_tell_one_story():
    """The same answer events give the same standing on both paths:
    curriculum_map.build_standings (what load_standings feeds the day card)
    and topic_learning_state (the coach)."""
    from services import curriculum_map as cm

    for build in ("alone", "slip", "wrong", "helped"):
        db = _DB()
        if build in ("alone", "slip"):
            await _say(db, SQUARE, 3, True)
        if build == "slip":
            await _say(db, SQUARE, 1, False, start=3, at=T0 + timedelta(days=2))
        if build == "wrong":
            await _say(db, SQUARE, 3, False)
        if build == "helped":
            await _say(db, SQUARE, 2, True, help_state="hint")
        day = cm.build_standings(cm.curriculum_map(), [], {}, {}, {}, (), db.coaching_topics.docs)
        st = day["skill:endgame_rule_of_square"]
        rows = cm.memory_answer_rows(db.coaching_topics.docs, [SQUARE])[SQUARE]
        assert am.learning_state(st, rows) == _state(db), build
        assert (st.state, st.needs_reinforcement) == \
            (cm.standing_from_attempts(rows).state, cm.standing_from_attempts(rows).needs_reinforcement)


@pytest.mark.asyncio
async def test_load_standings_reads_coach_memory_answers():
    from services import curriculum_map as cm

    class _Cursor:
        def __init__(self, docs): self.docs = docs
        def sort(self, *a, **k): return self
        def limit(self, *a, **k): return self
        async def to_list(self, n=None): return list(self.docs)

    class _Find:
        def __init__(self, docs=()): self.docs = list(docs)
        def find(self, *a, **k): return _Cursor(self.docs)
        async def find_one(self, *a, **k): return None

    db = _DB()
    await _say(db, SQUARE, 3, True)

    class _StandingsDB:
        puzzle_attempts = _Find()
        teaching_games = _Find()
        coach_memory = _Find()
        coaching_topics = _Find(db.coaching_topics.docs)

        def __getitem__(self, name):
            return _Find()

    st = (await cm.load_standings(_StandingsDB(), UID, {}))["skill:endgame_rule_of_square"]
    assert st.established and st.state == cm.StudentState.CAN_DO_ALONE


def test_a_game_used_idea_taught_here_keeps_its_look_back():
    from services import curriculum_map as cm

    taught = cm.IdeaStanding(state=cm.StudentState.USED_IN_GAMES, from_games=True,
                             first_practised=T0)
    only_games = cm.IdeaStanding(state=cm.StudentState.USED_IN_GAMES, from_games=True)
    assert cm.look_back_due_date(taught, []) == (T0 + timedelta(days=3)).date()
    assert cm.look_back_due_date(only_games, []) is None


# ---------------------------------------------------------------------------
# Each of the five answer surfaces feeds the state
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_find_answers_feed_the_state():
    db = _db_with_moves(3)
    for i in range(3):
        await _answer(db, i, False)
    assert _state(db, "lesson:theme:fork")["state"] == am.STRUGGLING


@pytest.mark.asyncio
async def test_calculation_test_answers_feed_the_state():
    db = _DB()
    for i in range(3):
        await am.calc_answered(db, UID, {"position_id": f"g1:{10 + i}", "found_the_idea": True,
                                         "sound_through": True, "created_at": T0 + timedelta(minutes=i)})
    assert _state(db, am.CALC_TOPIC)["state"] == am.SOLID_ALONE


@pytest.mark.asyncio
async def test_probe_answers_feed_the_state():
    db = _DB()
    for i in range(2):
        await am.probe_answered(db, UID, {"item_id": f"r{i}", "task": "opponent_reply", "verdict": "correct",
                                          "hint_shown": True, "retry_index": 0}, now=T0 + timedelta(minutes=i))
    assert _state(db, "opponent_threats")["state"] == am.WITH_HELP


@pytest.mark.asyncio
async def test_play_from_own_position_feeds_the_state(engine):
    db = _pwc_db()
    await am.position_answered(db, UID, _session(), "e5e4", now=T0)
    out = _state(db, "lesson:theme:fork")
    assert out["state"] == am.WITH_HELP and out["evidence"]["last_help_surface"] == am.POSITION_SURFACE


@pytest.mark.asyncio
async def test_the_endgame_lesson_feeds_the_state_and_the_day_card():
    from services import curriculum_map as cm

    db = _DB()
    await _lesson(db, 0)
    await _lesson(db, 1, correct=False)
    await _lesson(db, 2, correct=False)
    await _lesson(db, 3, correct=False)
    assert _state(db)["state"] == am.STRUGGLING
    day = cm.build_standings(cm.curriculum_map(), [], {}, {}, {}, (), db.coaching_topics.docs)
    assert day["skill:endgame_rule_of_square"].state == cm.StudentState.CAN_DO_WITH_HELP


# ---------------------------------------------------------------------------
# One truth: the coach's method and next-conversation read idea_state
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_next_conversation_carries_the_learning_state(stubs):
    right = await _find_answers_then_two_missed_forks(True, stubs)
    wrong = await _find_answers_then_two_missed_forks(False, stubs)
    assert right["learning_state"]["state"] == am.SOLID_ALONE
    assert right["learning_state"]["evidence"]["topic_key"] == "lesson:theme:fork"
    assert wrong["learning_state"]["state"] == am.STRUGGLING
    assert wrong["learning_state"]["decision"] == "worked_example"


@pytest.mark.asyncio
async def test_a_slip_is_taught_again_not_treated_as_known():
    db = _DB()
    await _say(db, "lesson:theme:fork", 3, True)
    assert cr._method_for("missed_tactic", db.coaching_topics.docs, game_missed=2) == "own_game_positions"
    await _say(db, "lesson:theme:fork", 1, False, start=3, at=T0 + timedelta(days=2))
    assert am.idea_state("missed_tactic", db.coaching_topics.docs)["state"] == am.SLIPPED
    assert cr._method_for("missed_tactic", db.coaching_topics.docs, game_missed=2) == "explain_idea"


@pytest.mark.asyncio
async def test_a_done_alone_event_with_no_answers_still_counts_and_can_slip():
    """A checkpoint game against the coach, all chances kept with no help:
    done alone with no answer rows behind it. A fresh miss later slips."""
    db = _DB()
    await cr.record(db, UID, "lesson:theme:fork", "shown_independently", "pwc",
                    ref={"kind": "pwc_session", "id": "s1"}, now=T0)
    assert am.idea_state("missed_tactic", db.coaching_topics.docs)["state"] == am.SOLID_ALONE
    await _say(db, "lesson:theme:fork", 1, False, at=T0 + timedelta(days=1))
    assert am.idea_state("missed_tactic", db.coaching_topics.docs)["state"] == am.SLIPPED


# ---------------------------------------------------------------------------
# Step 6 (Mohit, 16 Dec): a page that names the idea first never proves "alone"
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
@pytest.mark.parametrize("surface,ref", [
    ("curriculum", {"kind": "solve_attempt", "id": "drill1"}),               # the theme drill, before Step 6
    ("diagnostic", {"kind": "diagnostic_attempt", "id": "s#1"}),             # the placement diagnostic
    ("first_steps", {"kind": "learning_session", "id": "cls1"}),             # a class pass, same sitting
])
async def test_an_old_done_alone_event_from_a_page_that_named_the_idea_is_read_as_help(surface, ref):
    db = _DB()
    await cr.record(db, UID, "lesson:theme:fork", "shown_independently", surface, ref=ref, now=T0)
    assert am.idea_state("missed_tactic", db.coaching_topics.docs)["state"] == am.NO_EVIDENCE
    assert not cr.knows_idea("missed_tactic", db.coaching_topics.docs)


@pytest.mark.asyncio
async def test_a_skill_lesson_and_a_later_class_recall_still_prove_alone():
    db = _DB()
    await cr.record(db, UID, "lesson:skill:mate_kq_vs_k", "shown_independently", "curriculum",
                    ref={"kind": "lesson", "id": "q1"}, now=T0)
    await cr.record(db, UID, "lesson:steps:captures", "shown_independently", "first_steps",
                    ref={"kind": "learning_session", "id": "rec1"}, now=T0, answer="right_alone")
    assert cr.knows_idea("lesson:skill:mate_kq_vs_k", db.coaching_topics.docs)
    assert cr.knows_idea("lesson:steps:captures", db.coaching_topics.docs)


# ---------------------------------------------------------------------------
# A hint opened before the guess is help (FindFirst, ai-lesson-builder)
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_a_guess_after_the_hint_is_right_with_help_never_alone(monkeypatch):
    import sys
    import types

    async def items(db, user_id, puzzle_id):
        return [{"topic_key": "lesson:ai:cg-12-06", "item_id": "cg-12-06:g0:m10"}]

    monkeypatch.setitem(sys.modules, "services.ai_lessons",
                        types.SimpleNamespace(lesson_items_for_puzzle=items))
    db = _db_with_moves(1)
    db.puzzle_attempts.docs.append({"user_id": UID, "puzzle_id": "g0_m10"})
    await am.find_answered(db, UID, {"puzzle_id": "g0_m10", "correct": True, "at": T0,
                                     "measurement": {"assistance": "not_measured"}},
                           {"fen": f"{FEN}#0", "pattern_type": "missed_tactic"},
                           asked_first=True, hint_used=True)
    for key in ("lesson:theme:fork", "lesson:ai:cg-12-06"):
        assert {e["answer"] for e in _topic(db, key)["events"]} == {am.RIGHT_WITH_HELP}, key


def test_the_route_accepts_hint_used():
    from routes.lab import MoveEvaluationRequest

    body = MoveEvaluationRequest(puzzle_id="g_m1", user_move="e2e4", asked_first=True, hint_used=True)
    assert body.hint_used is True
    assert MoveEvaluationRequest(puzzle_id="g_m1", user_move="e2e4").hint_used is False


# --- an AI lesson step on screen names the idea -----------------------------
# Coordinator's decision, 16 Dec, on Mohit's Step 6b: the recorded assistance
# level reflects what the student actually received. The lesson page carries
# the need's title (ai_lessons.py), so the idea is named whether or not the
# hint was opened, and 565dc4884's rule applies: a page that names the idea is
# help, never alone. The page keeps sending asked_first; the server decides.

def _lesson_step(monkeypatch, steps=(("lesson:ai:free_piece", "step1"),)):
    """Make the find puzzle belong to an AI lesson step, or to none."""
    from services import ai_lessons

    async def fake(db, user_id, puzzle_id):
        return [{"topic_key": t, "item_id": i} for t, i in steps]

    monkeypatch.setattr(ai_lessons, "lesson_items_for_puzzle", fake)


async def _find(db, i, *, correct=True, asked_first=True, hint_used=False, tries=1):
    pid = f"g{i}_m{10 + i}"
    for _ in range(tries):
        db.puzzle_attempts.docs.append({"user_id": UID, "puzzle_id": pid})
    attempt = {"puzzle_id": pid, "correct": correct, "at": T0 + timedelta(minutes=i),
               "measurement": {"assistance": "not_measured"}}
    return await am.find_answered(db, UID, attempt,
                                  {"fen": f"{FEN}#{i}", "pattern_type": "missed_tactic"},
                                  asked_first=asked_first, hint_used=hint_used)


def _help_states(db, key="lesson:theme:fork"):
    return {e.get("help") for e in (_topic(db, key) or {}).get("events") or []}


@pytest.mark.asyncio
async def test_a_lesson_step_with_no_hint_is_helped_not_alone(monkeypatch):
    db = _db_with_moves(1)
    _lesson_step(monkeypatch)
    await _find(db, 0, asked_first=True, hint_used=False)
    assert _help_states(db) == {"idea_named"}, "the lesson named the idea, so not alone"
    assert "right_alone" not in {e["answer"] for e in _topic(db, "lesson:theme:fork")["events"]}


@pytest.mark.asyncio
async def test_a_lesson_step_with_the_hint_opened_stays_hint(monkeypatch):
    # hint_used is the stronger statement: it says what was actually opened.
    db = _db_with_moves(1)
    _lesson_step(monkeypatch)
    await _find(db, 0, asked_first=True, hint_used=True)
    assert _help_states(db) == {"hint"}


@pytest.mark.asyncio
async def test_no_lesson_step_on_a_first_try_is_still_alone(monkeypatch):
    # The control. Without it the two tests above would pass just as well if
    # every find answer were marked helped, which would be a worse bug.
    db = _db_with_moves(1)
    _lesson_step(monkeypatch, steps=())
    await _find(db, 0, asked_first=True, hint_used=False)
    assert _help_states(db) == {"none"}
    assert {e["answer"] for e in _topic(db, "lesson:theme:fork")["events"]} == {"right_alone"}


# --- Watch reads the student's theme ideas (Step 8, point 5) ---------------------------------------

@pytest.mark.asyncio
async def test_watch_memory_reads_each_theme_idea_state_and_nothing_else():
    db = _DB()
    await _say(db, "lesson:theme:fork", 3, True)                         # done alone
    await _say(db, "lesson:theme:skewer", 2, True, help_state="hint")    # right only with help
    await _say(db, "lesson:theme:pin", 1, False)                         # wrong once, never right
    await _say(db, SQUARE, 3, False)                                     # not a theme: not read
    mem = am.watch_memory(db.coaching_topics.docs)
    assert mem == {"fork": am.SOLID_ALONE, "skewer": am.WITH_HELP, "pin": am.WATCH_OPEN}


def test_watch_memory_of_nothing_is_empty_and_never_raises():
    assert am.watch_memory([]) == {}
    assert am.watch_memory([{"topic_key": "lesson:theme:fork", "events": "not a list"}]) == {}
