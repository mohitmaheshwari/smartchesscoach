"""First Steps for a signed-in student (routes/first_steps.py).

Same classes, grading and session rows as an academy child's class link,
keyed by the student's own user_id. Uses the academy tests' in-memory Mongo.
"""
from __future__ import annotations

import asyncio
import os
import sys

import pytest
from fastapi import HTTPException

_BACKEND_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if _BACKEND_ROOT not in sys.path:
    sys.path.insert(0, _BACKEND_ROOT)

from routes import academy as ac  # noqa: E402
from routes import first_steps as routes  # noqa: E402
from routes.auth import User  # noqa: E402
from tests.test_academy_routes import _DB  # noqa: E402
from tests.test_habit_positions import stored  # noqa: E402,F401  (fixture)
from services import first_steps as fs  # noqa: E402
from services import habit_positions as hp  # noqa: E402

ME = User(user_id="user_new", email="new@example.com", name="New Student")
OTHER = User(user_id="user_other", email="other@example.com", name="Other")

ROOK = {
    "rook-meet": [{"square": "d4"}],
    "rook-lines": [{"square": s} for s in ("a4", "b4", "c4", "e4", "f4", "g4", "h4",
                                           "d1", "d2", "d3", "d5", "d6", "d7", "d8")],
    "rook-blocked": [{"square": "a7"}] + [{"square": s} for s in ("a2", "a3", "a4", "b1", "c1", "d1",
                                                                   "e1", "f1", "g1")],
    "rook-take": [{"square": "d5"}],
    "rook-stars-1": [{"square": s} for s in ("a6", "f6", "f2")],
    "rook-stars-2": [{"square": s} for s in ("b1", "b6", "b3", "d3", "d6", "h6")],
    "rook-check": [{"square": s} for s in ("b3", "b4", "b1", "a2", "c2", "d2", "e2")],
}


@pytest.fixture
def db():
    database = _DB()
    ac.set_db(database)
    yield database
    ac.set_db(None)


def run(coro):
    return asyncio.run(coro)


def _answer(view, answer, user=ME):
    return run(routes.first_steps_answer({"session_id": view["session_id"],
                                          "item_id": view["current"]["id"], "answer": answer}, user=user))


def test_a_new_student_starts_with_the_rook_and_the_board_judges_every_tap(db):
    home = run(routes.first_steps_home(user=ME))
    assert home["next"]["id"] == "rook" and home["open"] is None
    view = run(routes.first_steps_start({}, user=ME))
    assert view["class_id"] == "rook" and view["current"]["id"] == "rook-meet"
    assert "expect" not in view["current"]              # the answer never goes to the page
    wrong = _answer(view, {"square": "b2"})
    assert wrong["result"]["outcome"] == "wrong" and wrong["result"]["kind"] == "wrong_piece"
    right = _answer(view, {"square": "d4"})
    assert right["result"]["outcome"] == "right"
    row = db["academy_class_sessions"].rows[0]
    assert row["user_id"] == ME.user_id and row["student_id"] is None and row["self_serve"] is True
    # Starting again resumes the open lesson rather than opening a second one.
    assert run(routes.first_steps_start({}, user=ME))["session_id"] == view["session_id"]


def test_another_account_cannot_answer_in_my_lesson(db):
    view = run(routes.first_steps_start({}, user=ME))
    with pytest.raises(HTTPException) as e:
        _answer(view, {"square": "d4"}, user=OTHER)
    assert e.value.status_code == 409


def test_passing_the_rook_leads_to_the_bishop_in_the_students_own_words(db):
    view = run(routes.first_steps_start({}, user=ME))
    sid = view["session_id"]
    while view["current"] is not None:
        for a in ROOK[view["current"]["id"]]:
            _answer(view, a)
        view = run(routes.first_steps_next({"session_id": sid}, user=ME))
    summary = view["summary"]
    assert summary["passed"] is True and summary["next"] == "The bishop"
    assert summary["say"].startswith("You now know how the rook moves")
    assert summary["rule"]
    home = run(routes.first_steps_home(user=ME))
    assert home["next"]["id"] == "bishop" and home["classes"][0]["passed"] is True
    assert run(routes.first_steps_start({}, user=ME))["class_id"] == "bishop"


def test_academy_sessions_are_not_mine(db):
    db["academy_class_sessions"].rows.append({
        "session_id": "cls_academy", "student_id": "stu_1", "user_id": ME.user_id,
        "kind": "class", "class_id": "rook", "passed": True, "started_at": "2026-01-01",
        "items": [], "index": 0, "item_state": {}})
    assert run(routes.first_steps_home(user=ME))["next"]["id"] == "rook"


# --------------------------------------------------------------------------
# The day card's way in (curriculum map, basics family)
# --------------------------------------------------------------------------
def test_the_day_card_opens_the_class_it_names_not_the_rook(db):
    view = run(routes.first_steps_start({"class_id": "captures"}, user=ME))
    assert view["class_id"] == "captures" and view["kind"] == "class"
    assert "cap-recall" not in [r["item_id"] for r in db["academy_class_sessions"].rows[0]["items"]]
    # Asked again, the same open class comes back.
    assert run(routes.first_steps_start({"class_id": "captures"}, user=ME))["session_id"] == view["session_id"]
    with pytest.raises(HTTPException) as nope:
        run(routes.first_steps_start({"class_id": "no_such_class"}, user=ME))
    assert nope.value.status_code == 404


def test_a_look_back_is_the_class_recall_item_alone_and_is_not_a_pass(db, monkeypatch):
    from services import habit_positions as hp

    monkeypatch.setattr(hp, "pools", lambda: {})     # no real-game positions: the class's own item
    view = run(routes.first_steps_start({"class_id": "captures", "recall": True}, user=ME))
    assert view["kind"] == "recall" and view["count"] == 1 and view["current"]["id"] == "cap-recall"
    _answer(view, {"choice": "no"})
    done = run(routes.first_steps_next({"session_id": view["session_id"]}, user=ME))
    assert done["summary"]["passed"] is True and done["summary"]["next_id"] is None
    assert done["summary"]["say"] == "Right first time."
    assert done["summary"]["rule"] == "Before every move, look at everything you can take."
    # A look back never counts as passing the class.
    assert ac._passed(db["academy_class_sessions"].rows) == []
    with pytest.raises(HTTPException):
        run(routes.first_steps_start({"class_id": "checkmate", "recall": True}, user=ME))   # no recall item


def test_a_habit_look_back_serves_the_real_position_the_day_card_named(db, stored):
    view = run(routes.first_steps_start({"class_id": "captures", "recall": True,
                                         "item": "real-win_free-007OE"}, user=ME))
    cur = view["current"]
    assert view["kind"] == "recall" and view["count"] == 1 and cur["id"] == "real-win_free-007OE"
    assert cur["kind"] == "move_goal" and cur["flip"] is True and "goal" not in cur   # the answer stays hidden
    _answer(view, {"move": "d4d1"})
    done = run(routes.first_steps_next({"session_id": view["session_id"]}, user=ME))
    assert done["summary"]["say"] == "Right first time."
    # The next look back, by a bare link, is one he has not had.
    again = run(routes.first_steps_start({"class_id": "captures", "recall": True}, user=ME))
    assert again["current"]["id"] == "real-win_free-00d6g"


def test_a_named_position_from_another_habit_is_not_served(db, stored):
    view = run(routes.first_steps_start({"class_id": "threats", "recall": True,
                                         "item": "real-win_free-007OE"}, user=ME))
    assert view["current"]["id"].startswith("real-save-")
    opening = run(routes.first_steps_start({"class_id": "opening_basics", "recall": True,
                                            "item": "real-save-0BS1o"}, user=OTHER))
    assert opening["current"]["id"] == "open-recall"


# --------------------------------------------------------------------------
# Practice on real games (the day after a habit class)
# --------------------------------------------------------------------------
def test_a_practice_serves_the_named_positions_and_counts_first_answers_in_words(db, stored):
    view = run(routes.first_steps_start({"class_id": "before_you_move", "practice": True,
                                         "items": "real-win_free-007OE,real-save-nope,real-save-0AaC0"}, user=ME))
    ids = [r["item_id"] for r in db["academy_class_sessions"].rows[0]["items"]]
    assert view["kind"] == "practice" and view["count"] == 3
    assert ids[:2] == ["real-win_free-007OE", "real-save-0AaC0"] and ids[2].startswith("real-")   # filled up
    assert view["current"]["part"] == "Practice"
    answers = {"real-win_free-007OE": "d4d1", "real-save-0AaC0": "d1f1", "real-save-0BS1o": "a4b6",
               "real-win_free-00d6g": "h3f5"}
    for iid in ids:
        cur = view["current"]
        assert cur["id"] == iid
        _answer(view, {"move": answers[iid]})
        view = run(routes.first_steps_next({"session_id": view["session_id"]}, user=ME))
    assert view["summary"]["say"] == "All three first time."
    assert view["summary"]["passed"] is True and view["summary"]["next_id"] is None
    assert ac._passed(db["academy_class_sessions"].rows) == []     # practice is never a class pass
    # A look back afterwards never repeats a practised position.
    back = run(routes.first_steps_start({"class_id": "before_you_move", "recall": True}, user=ME))
    assert back["current"]["id"] not in ids


def test_two_misses_out_of_three_say_we_will_come_back(db, stored):
    view = run(routes.first_steps_start({"class_id": "threats", "practice": True}, user=OTHER))
    assert view["count"] == 2                      # only two save positions in the test file
    wrong_then_right = {"real-save-0AaC0": ("b3b4", "d1f1"), "real-save-0BS1o": ("h2h3", "a4b6")}
    for _ in range(2):
        bad, good = wrong_then_right[view["current"]["id"]]
        assert _answer(view, {"move": bad}, user=OTHER)["result"]["outcome"] == "wrong"
        _answer(view, {"move": good}, user=OTHER)
        view = run(routes.first_steps_next({"session_id": view["session_id"]}, user=OTHER))
    assert view["summary"]["say"] == "None of two first time. We will come back to this one soon."
    assert view["summary"]["passed"] is False
    with pytest.raises(HTTPException) as none_left:
        run(routes.first_steps_start({"class_id": "threats", "practice": True}, user=OTHER))
    assert none_left.value.status_code == 409
    with pytest.raises(HTTPException) as no_pool:
        run(routes.first_steps_start({"class_id": "opening_basics", "practice": True}, user=OTHER))
    assert no_pool.value.status_code == 409


def test_sessions_the_route_writes_count_on_the_map_and_tick_the_day(db, stored):
    """The route stores times as ISO text (academy._now). The map and the
    day card's tick must read them: before 14 Dec they were skipped, so a
    passed class never counted and no class task was ever ticked."""
    from datetime import date, datetime, timedelta, timezone

    from services import curriculum_map as cm
    from services import daily_plan as dp

    now = datetime.now(timezone.utc)
    passed = {"session_id": "cls_p", "user_id": ME.user_id, "self_serve": True, "kind": "class",
              "class_id": "captures", "items": [], "item_state": {}, "passed": True,
              "started_at": (now - timedelta(days=1, minutes=9)).isoformat(),
              "finished_at": (now - timedelta(days=1)).isoformat()}
    run(ac.db["academy_class_sessions"].insert_one(passed))
    st = cm.standing_from_sessions([passed])
    # Passed in the sitting that taught it: he moves on, it is not yet "alone" (Step 6).
    assert st.moved_on and st.passed_at is not None and not st.established
    pick = cm.next_new(cm.curriculum_map(), {"steps:captures": st}, 800, now=now, family_order=("basics",))
    assert pick["practice"] is True and pick["reason_text"] == "You passed it yesterday."
    # The practice, done through the route, ticks today's practice task.
    view = run(routes.first_steps_start({"class_id": "captures", "practice": True}, user=ME))
    for _ in range(view["count"]):
        iid = view["current"]["id"]
        _answer(view, {"move": next(iter(fs.answers(hp.item_by_id(iid))))})
        view = run(routes.first_steps_next({"session_id": view["session_id"]}, user=ME))
    task = {"id": "practice:steps:captures", "action": "class", "class_id": "captures", "practice": True}
    got = run(dp._class_proofs(ac.db, ME.user_id, [task], now.date(), timezone.utc))
    assert got == {("captures", "practice"): 1}
