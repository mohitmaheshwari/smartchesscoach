"""What a diagnostic run passes on to the rest of the coaching, and the routes.

The old rules called one miss a weakness, named a "worst" area on a perfect
run, counted it again on every visit, closed a run nobody had answered, and
showed an error page for a legal move we had not graded.
"""
from __future__ import annotations

import asyncio
import re
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

import routes.diagnostic as routes
from services import diagnostic_service as ds

START = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"
USER = SimpleNamespace(user_id="u1", role="user", email="made-up@example.test")


class _One:
    """One collection, only what these routes use."""

    def __init__(self, *docs):
        self.docs, self.writes = list(docs), []

    def _hits(self, query):
        return [d for d in self.docs if all(
            d.get(k) == v for k, v in query.items() if not isinstance(v, dict))]

    async def find_one(self, query, projection=None, sort=None):
        rows = self._hits(query)
        if sort:
            rows = sorted(rows, key=lambda d: str(d.get(sort[0][0]) or ""), reverse=sort[0][1] < 0)
        return dict(rows[0]) if rows else None

    async def count_documents(self, query, limit=None):
        return len(self._hits(query))

    async def update_one(self, query, update, upsert=False):
        self.writes.append(update)
        for d in self._hits(query)[:1]:
            d.update(update.get("$set", {}))
            for k, v in update.get("$push", {}).items():
                d[k] = list(d.get(k) or []) + [v]
        return SimpleNamespace(modified_count=1)


class _DB:
    def __init__(self, session=None, games=0):
        self.diagnostic_sessions = _One(*([session] if session else []))
        self.coach_memory = _One({"user_id": "u1"})
        self.users = _One({"user_id": "u1", "name": "Made Up"})
        self.game_analyses = _One(*[{"user_id": "u1"}] * games)
        self.diagnostic_pool = _One()
        self.community_puzzles = _One()

    @property
    def focus(self):
        return [w["$set"].get("learning.current_focus") for w in self.coach_memory.writes]


@pytest.fixture
def counted(monkeypatch):
    """The weakness counter: every call is one more count against the student."""
    import player_profile_service as pps
    calls = []

    async def count(db, user_id, weaknesses):
        calls.extend((w["category"], w["subcategory"]) for w in weaknesses)

    async def profile(*a, **k):
        return {}

    monkeypatch.setattr(pps, "update_weakness_tracking", count)
    monkeypatch.setattr(pps, "get_or_create_profile", profile)
    return calls


def _v2(*answers, **extra):
    return {"user_id": "u1", "version": 2, "status": "in_progress", "opening_tier": "mid",
            "started_at": "2026-12-01", **extra,
            "attempts": [{"concept": c, "tier": t, "verdict": v, "puzzle_id": "p%d" % n,
                          "puzzle_rating": 1200, "attempted_at": "2026-12-01T10:%02d" % n}
                         for n, (c, t, v) in enumerate(answers)]}


def _v1(*answers, **extra):
    return {"user_id": "u1", "status": "in_progress", "started_at": "2026-12-01", **extra,
            "attempts": [{"issue_type": i, "difficulty": "intermediate", "is_correct": ok,
                          "puzzle_id": "p%d" % n, "attempted_at": "2026-12-01T10:%02d" % n}
                         for n, (i, ok) in enumerate(answers)]}


def _feed(db, session, finished=True):
    return asyncio.run(ds.feed_diagnosis(db, "u1", session, finished=finished))


def _call(monkeypatch, db, coro):
    monkeypatch.setattr(routes, "db", db)
    return asyncio.run(coro)


# ── problem 3: false weaknesses ───────────────────────────────────────────

def test_all_right_saves_no_weakness(counted):
    db = _DB()
    out = _feed(db, _v1(*[("piece_safety", True)] * 3, *[("missed_tactic", True)] * 3))
    assert out["headline_gap"] is None and out["growth_areas"] == []
    assert db.coach_memory.writes == [] and counted == []
    assert out["summary"] == "You found everything I asked. Let's try harder ones."


@pytest.mark.parametrize("tier", ["mid", "high"])
def test_one_miss_then_leaving_saves_no_weakness(counted, tier):
    db = _DB()
    out = _feed(db, _v2(("threat_response", tier, "MISSING")))
    assert out["headline_gap"] is None and db.focus == [] and counted == []


def test_two_misses_at_his_level_save_one_weakness(counted):
    db = _DB()
    out = _feed(db, _v2(("pin", "mid", "MISSING"), ("pin", "mid", "MISSING")))
    assert out["headline_gap"] == "pin" and db.focus == ["missed_pin"]
    assert counted == [("tactical", "pin_blindness")]


def test_games_lead_once_there_are_enough(counted):
    db = _DB(games=10)
    out = _feed(db, _v2(("pin", "mid", "MISSING"), ("pin", "mid", "MISSING")))
    assert out["headline_gap"] == "pin", "still shown to the student"
    assert db.focus == [] and counted == []


# ── problem 4: right names ────────────────────────────────────────────────

def test_every_idea_has_its_own_focus_and_a_real_weakness_name():
    from player_profile_service import WEAKNESS_CATEGORIES
    from services.diagnostic_reader import IDEAS
    for idea in set(IDEAS) - {"opponent_reply"}:  # only the first lesson asks that one
        weakness, focus = ds._IDEA_FEED[idea]
        assert focus
        assert weakness is None or weakness[1] in WEAKNESS_CATEGORIES[weakness[0]]
    for a, b in (("pin", "fork"), ("skewer", "fork"), ("discovered_attack", "fork")):
        assert ds._IDEA_FEED[a] != ds._IDEA_FEED[b]


# ── problem 5: a checkpoint is not another count ──────────────────────────

def test_leaving_five_times_then_finishing_counts_once(counted):
    db, s = _DB(), _v2(("pin", "mid", "MISSING"), ("pin", "mid", "MISSING"))
    for _ in range(5):
        _feed(db, s, finished=False)
    assert counted == []
    _feed(db, s)
    assert len(counted) == 1


# ── problem 6: finishing early with nothing answered ──────────────────────

def test_leaving_before_answering_keeps_the_diagnostic_open(monkeypatch, counted):
    db = _DB(_v2())
    out = _call(monkeypatch, db, routes.exit_diagnostic(user=USER, checkpoint=False))
    assert out["status"] == "in_progress" and out["diagnosis"] is None
    assert db.diagnostic_sessions.docs[0]["status"] == "in_progress"


def test_a_run_already_closed_with_no_answers_is_offered_again(monkeypatch):
    db = _DB(_v2(status="complete"))
    assert _call(monkeypatch, db, routes.get_status(user=USER))["status"] == "not_started"


def test_leaving_after_answering_still_finishes(monkeypatch, counted):
    db = _DB(_v2(("pin", "mid", "MISSING")))
    out = _call(monkeypatch, db, routes.exit_diagnostic(user=USER, checkpoint=False))
    assert out["status"] == "complete" and out["diagnosis"]["next"]["kind"] == "ask_again"


# ── problem 7: a legal move we cannot grade ───────────────────────────────

def test_v2_a_move_we_cannot_grade_moves_on(monkeypatch, counted):
    session = _v2(concept_order=list(ds.CONCEPT_PRIORITY), concept_progress={}, used_puzzle_ids=["x"],
                  current={"puzzle_id": "x", "concept": "fork", "tier": "mid", "fen_current": START})
    db = _DB(session)
    doc = {"puzzle_id": "x", "concept": "fork", "tier": "mid", "fen": START, "moves": ["e2e4"]}
    db.diagnostic_pool = _One(doc)

    async def another(concept, tier, used):
        return {**doc, "puzzle_id": "y"}

    monkeypatch.setattr(routes, "_v2_pick_puzzle", another)
    out = _call(monkeypatch, db, routes._v2_record_attempt(
        "u1", session, routes.AttemptRequest(puzzle_id="x", user_move_san="d4")))
    assert out["status"] == "in_progress" and out["verdict"] == "UNGRADED"
    assert out["puzzle"]["puzzle_id"] == "y"
    saved = db.diagnostic_sessions.docs[0]
    assert saved["attempts"][0]["verdict"] == "UNGRADED"
    assert saved["concept_progress"]["fork"]["verdicts"] == []
    assert not ds.read_session(saved)["per_concept"], "an ungraded answer says nothing about him"


def test_v2_a_wrong_answer_returns_the_right_move_and_saves_what_was_shown(monkeypatch, counted):
    # The page draws an arrow for the right move after a miss: it comes from
    # the stored solution line, never from the browser parsing words.
    doc = {"puzzle_id": "x", "concept": "fork", "tier": "mid", "fen": START, "moves": ["e2e4"],
           "grade_version": ds.DIAGNOSTIC_GRADE_VERSION, "multipv": [{"move_uci": "e2e4", "eval_cp": 30}]}
    doc["step_grades"] = [{"step": 0, "fen": START, "solution_uci": "e2e4", "solution_eval_cp": 30,
                           "grade_by_uci": {"e2e4": {"eval_after_cp": 30, "verdict": "UNDERSTOOD", "cp_loss": 0},
                                            "a2a3": {"eval_after_cp": -40, "verdict": "MISSING", "cp_loss": 70}}}]
    doc["grade_fingerprint"] = ds.diagnostic_grade_fingerprint(doc)
    session = _v2(concept_order=list(ds.CONCEPT_PRIORITY), concept_progress={}, used_puzzle_ids=["x"],
                  current={"puzzle_id": "x", "concept": "fork", "tier": "mid", "fen_current": START})
    db = _DB(session)
    db.diagnostic_pool = _One(doc)

    async def another(concept, tier, used):
        return {**doc, "puzzle_id": "y"}

    monkeypatch.setattr(routes, "_v2_pick_puzzle", another)
    out = _call(monkeypatch, db, routes._v2_record_attempt(
        "u1", session, routes.AttemptRequest(puzzle_id="x", user_move_san="a3", elapsed_s=12.5)))
    assert out["verdict"] == "MISSING"
    assert out["best_move_san"] == "e4" and out["best_move_uci"] == "e2e4"
    assert out["concept_number"] == 1 and out["concepts_total"] == len(ds.CONCEPT_PRIORITY)
    assert out["why_right"] is None, "e4 proves nothing on its own, so no reason is given"
    saved = db.diagnostic_sessions.docs[0]["attempts"][0]
    assert saved["fen_shown"] == START and saved["elapsed_s"] == 12.5
    assert saved["user_move_san"] == "a3" and saved["attempted_at"]
    assert counted == [], "one miss is not a weakness"


def test_v2_an_illegal_move_is_still_refused(monkeypatch):
    session = _v2(current={"puzzle_id": "x", "concept": "fork", "tier": "mid", "fen_current": START})
    db = _DB(session)
    db.diagnostic_pool = _One({"puzzle_id": "x", "concept": "fork", "tier": "mid", "fen": START, "moves": ["e2e4"]})
    with pytest.raises(routes.HTTPException) as e:
        _call(monkeypatch, db, routes._v2_record_attempt(
            "u1", session, routes.AttemptRequest(puzzle_id="x", user_move_san="Qh5")))
    assert e.value.status_code == 400


@pytest.mark.parametrize("puzzle", [None, {"fen": START, "issue_type": "piece_safety", "difficulty": "beginner"}])
def test_v1_a_position_we_cannot_grade_moves_on(monkeypatch, counted, puzzle):
    import services.verified_puzzle_runtime as vpr
    db = _DB(_v1(puzzle_ids=["a", "b"]))

    async def resolve(*a, **k):
        return puzzle

    monkeypatch.setattr(vpr, "resolve_verified_puzzle", resolve)
    out = _call(monkeypatch, db, routes.record_attempt(
        routes.AttemptRequest(puzzle_id="a", user_move_san="d4"), user=USER))
    assert out["status"] == "in_progress" and out["is_correct"] is None
    assert out["current_index"] == 2
    assert not ds.read_session(db.diagnostic_sessions.docs[0])["per_concept"]


# ── old results, read again ───────────────────────────────────────────────

def test_an_old_wrong_result_is_shown_corrected(monkeypatch):
    s = _v1(*[("piece_safety", True)] * 2, status="complete", completed_at="2026-09-01")
    s["diagnosis"] = {"growth_areas": ["Spotting hanging pieces"], "headline_gap": "piece_safety",
                      "per_category": {"piece_safety": {"correct": 2, "total": 2, "label": "Needs work"}}}
    db = _DB(s)
    out = _call(monkeypatch, db, routes.get_result(user=USER))["diagnosis"]
    assert out["headline_gap"] is None and out["per_concept"]["piece_safety"]["level"] == "solid"
    assert db.diagnostic_sessions.writes == [], "read again, never rewritten"


# ── problem 2: the label survives ─────────────────────────────────────────

def test_saving_memory_keeps_who_chose_the_focus():
    from services.coach_memory import _doc_to_memory, _memory_to_doc
    doc = {"user_id": "u1", "learning": {"current_focus": "missed_pin", "focus_source": "diagnostic"}}
    saved = _memory_to_doc(_doc_to_memory(doc))["learning"]
    assert (saved["current_focus"], saved["focus_source"]) == ("missed_pin", "diagnostic")
    assert _memory_to_doc(_doc_to_memory({"user_id": "u2"}))["learning"]["focus_source"] is None


# ── words ─────────────────────────────────────────────────────────────────

def test_the_summary_is_plain_and_never_names_a_worst_idea():
    runs = [_v2(("fork", "mid", "UNDERSTOOD"), ("fork", "mid", "UNDERSTOOD"), ("pin", "mid", "MISSING"), ("pin", "mid", "MISSING")),
            _v2(("pin", "mid", "MISSING")), _v2(("fork", "high", "UNDERSTOOD"), ("fork", "high", "UNDERSTOOD")),
            _v2(("fork", "high", "MISSING")), _v2(("fork", "mid", "PARTIAL"))]
    for s in runs:
        text = ds.read_session(s)["summary"]
        assert text and not re.search(r"\d|weak|worst|gap", text), text
        assert all(len(x.split()) <= 12 for x in re.split(r"[.!?]", text)), text
    assert ds.read_session(runs[0])["summary"] == "Forks went well. Next, we'll work on pins."


@pytest.mark.parametrize("fen, uci, said", [
    ("6k1/5ppp/8/8/8/8/5PPP/R5K1 w - - 0 1", "a1a8", "Ra8# is checkmate."),
    ("4k3/8/8/3n4/8/8/3R4/4K3 w - - 0 1", "d2d5", "Rxd5 wins the knight."),
    # A free pawn is true but is rarely why a puzzle's move is right: nothing said.
    ("4k3/8/8/3p4/8/8/3R4/4K3 w - - 0 1", "d2d5", None),
    # Taken back, and taken again: still a rook up, and the line says only that.
    ("8/6p1/7p/8/6P1/8/1kr1r2P/4RK2 w - - 0 1", "e1e2", "Rxe2 wins the rook."),
    # The same knight, guarded: taking it proves nothing, so nothing is said.
    ("4k3/8/4p3/3n4/8/8/3R4/4K3 w - - 0 1", "d2d5", None),
    # A quiet move: no proved fact, no reason.
    (START, "e2e4", None),
    # Not legal here: no reason rather than a wrong one.
    (START, "e2e5", None),
])
def test_the_reason_under_the_right_move_is_only_what_is_proved(fen, uci, said):
    assert ds.proved_reason(fen, uci) == said


def test_a_capture_that_drops_something_elsewhere_is_not_called_a_win():
    # Bxh7 takes a loose knight, but the bishop on d3 was blocking the rook
    # on d8 from the queen on d1: Rxd1 Kxd1 wins more back than the knight.
    fen = "3rk3/7n/8/8/8/3B4/8/3QK3 w - - 0 1"
    assert ds.proved_reason(fen, "d3h7") is None
    # With the queen off that file the same capture is a clean win.
    assert ds.proved_reason("3rk3/7n/8/8/8/3B4/8/4K2Q w - - 0 1", "d3h7").startswith("Bxh7 wins the knight")
