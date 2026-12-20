"""The probe delivery surface: /diagnostic/probe/{next,answer,observations}.

This is the test that answers "can one probe reach a real person and come
back graded", which is the thing the whole AS provider was built for and
the thing no amount of item authoring substitutes for.

The pack's Batch 1 names the cases it wants covered -- skip, hints,
retries, equivalent solutions and no feedback leakage -- and each has its
own test below.

An in-memory stand-in for Mongo; the route functions are called directly
with a User, so no HTTP client or live backend is needed.
"""

from __future__ import annotations

import asyncio
import os
import sys

import pytest

_BACKEND_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if _BACKEND_ROOT not in sys.path:
    sys.path.insert(0, _BACKEND_ROOT)

from fastapi import HTTPException                              # noqa: E402

from routes import diagnostic as routes                        # noqa: E402
from routes.auth import User                                   # noqa: E402
from services.detector_probe import (ProbeItem, load_item_bank,  # noqa: E402
                                     public_item)


# ---------------------------------------------------------------------
# a very small Mongo
# ---------------------------------------------------------------------
def _matches(doc, query):
    for key, cond in (query or {}).items():
        value = doc.get(key)
        if isinstance(cond, dict):
            for op, arg in cond.items():
                if op == "$in" and value not in arg:
                    return False
                if op == "$ne" and value == arg:
                    return False
        elif value != cond:
            return False
    return True


class _Cursor:
    def __init__(self, rows):
        self._rows = rows

    async def to_list(self, length=None):
        return [dict(r) for r in self._rows[:length]]


class _Coll:
    def __init__(self):
        self.rows = []

    def find(self, query=None, projection=None):
        return _Cursor([r for r in self.rows if _matches(r, query)])

    async def find_one(self, query=None, projection=None):
        return next((dict(r) for r in self.rows if _matches(r, query)), None)

    async def insert_one(self, doc):
        self.rows.append(dict(doc))

    async def count_documents(self, query):
        return len([r for r in self.rows if _matches(r, query)])

    async def distinct(self, field, query=None):
        return sorted({r.get(field) for r in self.rows
                       if _matches(r, query) and r.get(field) is not None})


class _DB:
    def __init__(self):
        self._colls = {}

    def __getitem__(self, name):
        return self._colls.setdefault(name, _Coll())

    def __getattr__(self, name):
        return self[name]


def _user(uid="u1"):
    return User(user_id=uid, email="%s@example.test" % uid, name=uid)


def _run(coro):
    """Run one coroutine on a loop of our own.

    This used to be asyncio.get_event_loop().run_until_complete(coro),
    which worked when this file ran alone and failed in every full-suite
    run: test_diagnostic_v2_opens_at_the_players_level.py closes the
    thread's loop, and every _run after it raised "There is no current
    event loop in thread 'MainThread'". 21 of these tests were reported
    as failures in the full suite and as passes on their own -- which is
    the worst arrangement, because the file was effectively not guarding
    anything whenever it was run with its neighbours. Found 2026-12-02
    while adding the context-arrow tests; the new test was simply the
    22nd casualty.
    """
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


@pytest.fixture(autouse=True)
def _db():
    db = _DB()
    routes.set_db(db)
    yield db
    routes.set_db(None)


# A tiny bank, so the tests do not depend on what the generator last
# produced. The FEN is the one verified in code in test_detector_probe.
FEN = "r3k2r/ppp2ppp/8/3N4/8/8/PPP2PPP/R3K2R w - - 0 1"
SRC = "test fixture, verified in code"

BANK = {
    "real1": ProbeItem(item_id="real1", row_ids=("CG-05-02", "CG-24-02"),
                       task="board_move", fen=FEN, accept=("Nxc7+",),
                       truth_source=SRC, prompt="Your move."),
    "real2": ProbeItem(item_id="real2", row_ids=("CG-05-02", "CG-24-02"),
                       task="board_move", fen=FEN, accept=("Nxc7+",),
                       truth_source=SRC, prompt="Your move."),
    "ctrl1": ProbeItem(item_id="ctrl1", row_ids=("CG-08-01",),
                       task="concept_discrimination", fen=FEN,
                       accept=("no",), control_kind="no_opportunity",
                       truth_source=SRC, max_taps=1,
                       prompt="Can you win material with a knight fork here?",
                       note="control. Absence of a label is not proof."),
}


@pytest.fixture(autouse=True)
def _bank(monkeypatch):
    monkeypatch.setattr(routes, "_probe_bank", lambda: dict(BANK))
    yield


# =====================================================================
# NO FEEDBACK LEAKAGE -- the one that matters most
# =====================================================================

def test_the_served_item_carries_none_of_the_answer_fields():
    out = _run(routes.next_probe_item(user=_user()))
    item = out["item"]
    for forbidden in ("accept", "truth_source", "answer_is_none",
                      "control_kind", "class_of_move", "note"):
        assert forbidden not in item, forbidden


def test_a_control_item_is_indistinguishable_from_a_real_one():
    """If the payload differs in shape, the shape IS the answer."""
    real = public_item(BANK["real1"])
    ctrl = public_item(BANK["ctrl1"])
    assert set(real) == set(ctrl)
    # And nothing in the control's payload says "control".
    assert "control" not in str(ctrl).lower()


def test_offering_unsure_does_not_depend_on_the_answer():
    """Offering 'unsure' only on hard items would itself be a hint."""
    assert public_item(BANK["real1"])["may_answer_unsure"] is True
    assert public_item(BANK["ctrl1"])["may_answer_unsure"] is True


def test_the_truth_is_revealed_only_after_an_answer_is_submitted():
    served = _run(routes.next_probe_item(user=_user()))["item"]
    assert "accepted_answers" not in served
    res = _run(routes.answer_probe_item(
        routes.ProbeAnswerRequest(item_id="real1", answer="d5c7"),
        user=_user()))
    assert res["accepted_answers"] == ["Nxc7+"]
    assert res["truth_source"] == SRC


def test_side_to_move_is_stated_and_correct():
    """The omission that made every legacy card print 'Black to move'."""
    assert public_item(BANK["real1"])["side_to_move"] == "white"


# =====================================================================
# EQUIVALENT SOLUTIONS
# =====================================================================

def test_a_uci_answer_is_accepted_for_a_san_authored_item():
    res = _run(routes.answer_probe_item(
        routes.ProbeAnswerRequest(item_id="real1", answer="d5c7"),
        user=_user()))
    assert res["verdict"] == "correct"
    assert res["counted"] is True


def test_a_san_answer_is_accepted_too():
    res = _run(routes.answer_probe_item(
        routes.ProbeAnswerRequest(item_id="real1", answer="Nxc7+"),
        user=_user()))
    assert res["verdict"] == "correct"


# =====================================================================
# SKIP and UNSURE
# =====================================================================

def test_a_skip_is_stored_and_is_not_a_wrong_answer(_db):
    res = _run(routes.answer_probe_item(
        routes.ProbeAnswerRequest(item_id="real1", skipped=True),
        user=_user()))
    assert res["verdict"] == "skipped"
    assert res["counted"] is False
    assert len(_db[routes.PROBE_ATTEMPTS].rows) == 1


def test_unsure_is_stored_and_is_not_a_wrong_answer():
    res = _run(routes.answer_probe_item(
        routes.ProbeAnswerRequest(item_id="real1", unsure=True),
        user=_user()))
    assert res["verdict"] == "skipped"
    assert res["counted"] is False


# =====================================================================
# HINTS and RETRIES
# =====================================================================

def test_a_solve_after_a_hint_is_stored_graded_and_not_counted():
    res = _run(routes.answer_probe_item(
        routes.ProbeAnswerRequest(item_id="real1", answer="d5c7",
                                  hint_shown=True),
        user=_user()))
    assert res["verdict"] == "correct"
    assert res["counted"] is False
    assert "hint" in res["why_not_counted"]


def test_a_second_answer_is_a_retry_and_the_first_is_kept(_db):
    """The first unaided answer is the measurement. Letting a later one
    overwrite it turns every probe into 'can he get there eventually'."""
    _run(routes.answer_probe_item(
        routes.ProbeAnswerRequest(item_id="real1", answer="Nb4"),
        user=_user()))
    second = _run(routes.answer_probe_item(
        routes.ProbeAnswerRequest(item_id="real1", answer="d5c7"),
        user=_user()))
    rows = _db[routes.PROBE_ATTEMPTS].rows
    assert len(rows) == 2
    assert [r["retry_index"] for r in rows] == [0, 1]
    assert rows[0]["verdict"] == "incorrect"      # the first still stands
    assert second["verdict"] == "correct"
    assert second["counted"] is False             # but it does not count


# =====================================================================
# SERVING ORDER
# =====================================================================

def test_an_answered_item_is_never_served_again():
    first = _run(routes.next_probe_item(user=_user()))["item"]["item_id"]
    _run(routes.answer_probe_item(
        routes.ProbeAnswerRequest(item_id=first, answer="d5c7"),
        user=_user()))
    second = _run(routes.next_probe_item(user=_user()))["item"]
    assert second["item_id"] != first


def test_one_persons_answers_do_not_affect_another():
    first = _run(routes.next_probe_item(user=_user("a")))["item"]["item_id"]
    _run(routes.answer_probe_item(
        routes.ProbeAnswerRequest(item_id=first, answer="d5c7"),
        user=_user("a")))
    other = _run(routes.next_probe_item(user=_user("b")))["item"]
    assert other["item_id"] == first


def test_the_first_taps_spread_across_rows_rather_than_draining_one():
    """With a measured median of ONE answer per session, serving items in
    name order means every short session probes the same single row and
    the rest stay at zero while the bank looks full."""
    # This fixture bank holds only two distinct rows, so two taps is the
    # most that CAN differ; the third must repeat and that is correct.
    # The shipped bank has four rows and is checked separately below.
    u = _user()
    served = []
    for _ in range(2):
        out = _run(routes.next_probe_item(user=u))
        item = out["item"]
        if item is None:
            break
        served.append(out["serving_row"])
        _run(routes.answer_probe_item(
            routes.ProbeAnswerRequest(item_id=item["item_id"], skipped=True),
            user=u))
    assert len(set(served)) == len(served) == 2, served


def test_a_control_is_served_early_and_not_after_every_real_item(monkeypatch):
    """A row whose observation REQUIRES a control must meet one soon.

    Item-id order served all 40 CG-15-06 real items before the first
    control ("p1506-" sorts before "p1506c-"), so any session shorter
    than the bank never answered one and the row abstained forever while
    looking well supplied. Found by scripts/probe_actor.py: the actor who
    answered 60 of 60 correctly still got no verdict.
    """
    bank = load_item_bank()
    if not bank:
        pytest.skip("no generated item bank in this checkout")
    monkeypatch.setattr(routes, "_probe_bank", lambda: bank)
    u = _user("ctrl-order")
    kinds = []
    for _ in range(8):
        out = _run(routes.next_probe_item(user=u))
        item = out["item"]
        if item is None:
            break
        kinds.append(bank[item["item_id"]].is_control())
        _run(routes.answer_probe_item(
            routes.ProbeAnswerRequest(item_id=item["item_id"], skipped=True),
            user=u))
    assert any(kinds), "no control in the first eight items"


def test_on_the_shipped_bank_the_first_three_taps_hit_three_rows(monkeypatch):
    bank = load_item_bank()
    if not bank:
        pytest.skip("no generated item bank in this checkout")
    monkeypatch.setattr(routes, "_probe_bank", lambda: bank)
    u = _user("shipped")
    served = []
    for _ in range(3):
        out = _run(routes.next_probe_item(user=u))
        item = out["item"]
        if item is None:
            break
        served.append(out["serving_row"])
        _run(routes.answer_probe_item(
            routes.ProbeAnswerRequest(item_id=item["item_id"], skipped=True),
            user=u))
    assert len(set(served)) == 3, served


def test_row_id_filters_what_is_served():
    out = _run(routes.next_probe_item(row_id="CG-08-01", user=_user()))
    assert out["item"]["item_id"] == "ctrl1"


def test_running_out_of_items_is_a_clean_answer_not_an_error():
    u = _user()
    for item_id in ("real1", "real2", "ctrl1"):
        _run(routes.answer_probe_item(
            routes.ProbeAnswerRequest(item_id=item_id, skipped=True), user=u))
    out = _run(routes.next_probe_item(user=u))
    assert out["item"] is None
    assert out["remaining"] == 0


def test_an_unknown_item_is_rejected():
    with pytest.raises(HTTPException) as exc:
        _run(routes.answer_probe_item(
            routes.ProbeAnswerRequest(item_id="nope", answer="d5c7"),
            user=_user()))
    assert exc.value.status_code == 404


# =====================================================================
# CONFIDENCE: the server decides that it came before feedback
# =====================================================================

def test_confidence_arrives_with_the_answer_and_the_server_marks_it(_db):
    _run(routes.answer_probe_item(
        routes.ProbeAnswerRequest(item_id="real1", answer="d5c7",
                                  confidence=0.8),
        user=_user()))
    row = _db[routes.PROBE_ATTEMPTS].rows[0]
    assert row["confidence"] == 0.8
    assert row["confidence_before_feedback"] is True


def test_no_confidence_means_the_flag_is_false(_db):
    _run(routes.answer_probe_item(
        routes.ProbeAnswerRequest(item_id="real1", answer="d5c7"),
        user=_user()))
    assert _db[routes.PROBE_ATTEMPTS].rows[0][
        "confidence_before_feedback"] is False


def test_the_client_cannot_vouch_for_its_own_timing():
    """There is no field for it, so a client claiming the number came
    first is simply not asked."""
    fields = set(routes.ProbeAnswerRequest.model_fields)
    assert "confidence_before_feedback" not in fields


def test_there_is_no_endpoint_that_takes_a_confidence_on_its_own():
    """Which is what makes 'before feedback' true by construction."""
    paths = [r.path for r in routes.router.routes]
    assert "/diagnostic/probe/confidence" not in paths


# =====================================================================
# OBSERVATIONS
# =====================================================================

def test_observations_report_abstentions_and_not_just_findings():
    out = _run(routes.probe_observations(user=_user()))
    assert out["answers_recorded"] == 0
    assert out["abstained"], "a row missing from the list reads as passed"
    assert out["evidence_mode"] == "EXERCISE"
    assert out["may_claim_real_behaviour"] is False


def test_observations_stay_exercise_mode_once_answers_exist():
    u = _user()
    for item_id in ("real1", "real2"):
        _run(routes.answer_probe_item(
            routes.ProbeAnswerRequest(item_id=item_id, answer="d5c7",
                                      confidence=0.8), user=u))
    out = _run(routes.probe_observations(user=u))
    assert out["answers_recorded"] == 2
    assert out["evidence_mode"] == "EXERCISE"
    # Two answers cannot carry a trait, so every row still abstains.
    assert out["supported"] == {}
    assert out["abstained"]


def test_no_item_bank_is_a_503_and_not_an_empty_pass(monkeypatch):
    monkeypatch.setattr(routes, "_probe_bank", lambda: {})
    with pytest.raises(HTTPException) as exc:
        _run(routes.next_probe_item(user=_user()))
    assert exc.value.status_code == 503


# =====================================================================
# the shipped bank
# =====================================================================

def test_the_generated_bank_loads_and_every_item_is_servable():
    bank = load_item_bank()
    if not bank:
        pytest.skip("no generated item bank in this checkout")
    assert len(bank) >= 100
    for item in bank.values():
        pub = public_item(item)
        assert pub["fen"]
        assert pub["side_to_move"] in ("white", "black")
        assert pub["prompt"]
        for forbidden in ("accept", "truth_source", "control_kind", "note"):
            assert forbidden not in pub


def test_the_generated_bank_contains_controls_and_reals():
    bank = load_item_bank()
    if not bank:
        pytest.skip("no generated item bank in this checkout")
    controls = [i for i in bank.values() if i.is_control()]
    reals = [i for i in bank.values() if not i.is_control()]
    assert controls, "without a control the bank cannot measure anything"
    assert reals


# =====================================================================
# THE QUESTION'S OWN MOVE -- drawn, but never the answer
#
# Mohit, 2026-12-02: the opponent_reply prompt says "You played Rgxf4"
# and the board showed the position after Rgxf4 with nothing marking it,
# so reading the question meant finding a rook on f4 from SAN. The move
# is now sent so the board can draw it. These tests are what keeps that
# arrow from ever becoming the answer.
# =====================================================================

REPLY_FEN = "3q1k1r/5p2/4p2p/p2pP2Q/5R2/P1r5/6PP/5RK1 b - - 0 32"


def _reply_item(**kw):
    base = dict(item_id="rep1", row_ids=("CG-15-06",),
                task="opponent_reply", fen=REPLY_FEN,
                accept=("d8b6", "Qb6+"), truth_source=SRC,
                prompt="You played Rgxf4. What is the opponent's "
                       "strongest reply?",
                context_move="g4f4")
    base.update(kw)
    return ProbeItem(**base)


def test_the_move_the_question_names_is_sent_so_the_board_can_draw_it():
    pub = public_item(_reply_item())
    assert pub["context_move"] == "g4f4"


def test_the_context_move_is_never_one_of_the_accepted_answers():
    item = _reply_item()
    assert item.context_move not in item.accept
    # And the whole shipped bank, not just the fixture.
    bank = load_item_bank()
    if not bank:
        pytest.skip("no generated item bank in this checkout")
    for i in bank.values():
        if i.context_move:
            assert i.context_move not in i.accept, i.item_id


def test_a_find_the_move_item_is_sent_no_arrow_at_all():
    # The only move to draw on a board_move item is the opponent's setup
    # move, which on a Lichess puzzle usually creates the threat -- so
    # drawing it would turn "did you notice" into "can you answer when
    # told". Both halves are checked: the field is empty on the item,
    # and the task gate empties it even if the field is not.
    assert public_item(BANK["real1"])["context_move"] == ""
    smuggled = ProbeItem(item_id="x", row_ids=("CG-05-02",),
                         task="board_move", fen=FEN, accept=("Nxc7+",),
                         truth_source=SRC, prompt="Your move.",
                         context_move="d5c7")
    assert public_item(smuggled)["context_move"] == ""


def test_the_bank_loader_strips_an_arrow_that_points_at_the_answer(tmp_path):
    import json
    bad = tmp_path / "bank.json"
    bad.write_text(json.dumps({"items": [{
        "item_id": "bad1", "row_ids": ["CG-15-06"],
        "task": "opponent_reply", "fen": REPLY_FEN,
        "accept": ["d8b6", "Qb6+"], "truth_source": SRC,
        "prompt": "You played Rgxf4. What is the opponent's "
                  "strongest reply?",
        "context_move": "d8b6",
    }]}), encoding="utf-8")
    bank = load_item_bank(str(bad))
    # The item survives -- it is still a valid question -- but with no
    # arrow, because that arrow WAS the answer.
    assert "bad1" in bank
    assert bank["bad1"].context_move == ""


def test_every_arrow_in_the_shipped_bank_is_a_legal_move_in_its_position():
    # A wrong arrow is worse than no arrow: it reads as a fact about the
    # position. The backfill verified each one by replay; this checks the
    # file that actually ships.
    import chess
    bank = load_item_bank()
    if not bank:
        pytest.skip("no generated item bank in this checkout")
    drawn = 0
    for i in bank.values():
        if not i.context_move:
            continue
        drawn += 1
        board = chess.Board(i.fen)
        mv = chess.Move.from_uci(i.context_move)
        # The move was played to REACH this position, so it is not legal
        # from here; what must hold is that its destination square holds
        # a piece of the side that is NOT to move -- the piece he just
        # moved. Anything else means the arrow points at nothing.
        piece = board.piece_at(mv.to_square)
        assert piece is not None, i.item_id
        assert piece.color != board.turn, i.item_id
    assert drawn >= 40, "the bank lost its context arrows"


# =====================================================================
# TWO ITEMS FROM ONE PUZZLE -- found 2026-12-02
#
# All 40 real opponent_reply items were built from the same 40 Lichess
# puzzles as the 40 board_move items, and every one of those prompts
# states the board_move item's answer in SAN. Whichever is served
# second was being measured against someone who had been told.
# =====================================================================

def test_two_items_from_the_same_puzzle_never_reach_the_same_person():
    shared = {
        "a": ProbeItem(item_id="a", row_ids=("CG-05-02",),
                       task="board_move", fen=FEN, accept=("Nxc7+",),
                       truth_source="lichess_puzzles/03ysU moves[1]",
                       prompt="Your move."),
        "b": ProbeItem(item_id="b", row_ids=("CG-15-06",),
                       task="opponent_reply", fen=REPLY_FEN,
                       accept=("d8b6",),
                       truth_source="lichess_puzzles/03ysU moves[2]",
                       prompt="You played Nxc7+. What is the opponent's "
                              "strongest reply?"),
        "c": ProbeItem(item_id="c", row_ids=("CG-08-01",),
                       task="concept_discrimination", fen=FEN,
                       accept=("yes",),
                       truth_source="lichess_puzzles/07ZAn moves[1]",
                       prompt="Can you win material with a knight fork "
                              "here?", max_taps=1),
    }
    import routes.diagnostic as rd
    old = rd._probe_bank
    rd._probe_bank = lambda: dict(shared)
    try:
        first = _run(rd.next_probe_item(user=_user("u_share")))["item"]
        _run(rd.answer_probe_item(
            rd.ProbeAnswerRequest(item_id=first["item_id"], skipped=True),
            user=_user("u_share")))
        second = _run(rd.next_probe_item(user=_user("u_share")))["item"]
        assert second is not None
        # Whichever came first, the other item from puzzle 03ysU is gone.
        assert {first["item_id"], second["item_id"]} != {"a", "b"}
        assert second["item_id"] == "c"
    finally:
        rd._probe_bank = old


def test_the_shipped_bank_still_has_a_usable_number_of_positions():
    bank = load_item_bank()
    if not bank:
        pytest.skip("no generated item bank in this checkout")
    keys = {i.position_key() for i in bank.values()}
    # The exclusion above caps a session at one item per position, so
    # the number of POSITIONS is the real bank size.
    assert len(keys) >= 100, len(keys)


# =====================================================================
# THE FIRST LESSON (docs/meet_your_coach_scope.md, Scene 3)
# =====================================================================

LESSON = {
    "real1": {"moment": "move", "rating": 1200, "why": "Your knight takes the pawn.",
              "move": "d5c7"},
    "ctrl1": {"moment": "notice", "rating": 1000, "why": "None of them do.", "move": ""},
}


@pytest.fixture
def _lesson(monkeypatch):
    import services.onboarding_moments as om
    monkeypatch.setattr(om, "load_moments", lambda: LESSON)


def _lesson_next(u):
    return _run(routes.next_probe_item(context="first_lesson", user=u))["item"]


def test_the_first_lesson_serves_only_positions_it_can_explain(_lesson, monkeypatch):
    """real2 has no explanation, so the first lesson never shows it, even
    when it is all that is left."""
    monkeypatch.setattr(routes, "_probe_bank", lambda: {"real2": BANK["real2"]})
    assert _run(routes.next_probe_item(user=_user("fl1")))["item"]["item_id"] == "real2"
    assert _lesson_next(_user("fl1")) is None


def test_the_first_lesson_gives_nothing_away_before_the_answer(_lesson):
    item = _lesson_next(_user("fl2"))
    for hidden in ("why", "move", "explanation", "answer_move", "accept", "rating"):
        assert hidden not in item


def test_the_first_lesson_explains_after_the_answer(_lesson, _db):
    res = _run(routes.answer_probe_item(
        routes.ProbeAnswerRequest(item_id="real1", answer="d5c7",
                                  context="first_lesson"), user=_user("fl3")))
    assert res["explanation"] == "Your knight takes the pawn."
    assert res["answer_move"] == "d5c7"
    assert _db[routes.PROBE_ATTEMPTS].rows[0]["context"] == "first_lesson"


def test_the_ordinary_probe_is_unchanged_by_the_first_lesson(_lesson, _db):
    u = _user("fl4")
    assert "moment" not in _run(routes.next_probe_item(user=u))["item"]
    res = _run(routes.answer_probe_item(
        routes.ProbeAnswerRequest(item_id="real1", answer="d5c7"), user=u))
    assert "explanation" not in res and "answer_move" not in res
    assert "context" not in _db[routes.PROBE_ATTEMPTS].rows[0]


def test_the_first_lesson_says_what_a_notice_question_is_about(monkeypatch, _db):
    import services.onboarding_moments as om
    noted = {k: {**v, "note": "Checkmate means the king is attacked and has no way out."}
             if v["moment"] == "notice" else v for k, v in LESSON.items()}
    monkeypatch.setattr(om, "load_moments", lambda: noted)
    item = _lesson_next(_user("fl-note"))
    assert item["moment"] == "notice"
    assert item["note"] == "Checkmate means the king is attacked and has no way out."
