"""Watch with Coach keeps the student's answers, and ends with "Try one like it".

Step 6, F1 and F2 (FOUNDATION/m6/watch_scope.md; coordinator approved, 16 Dec).

F1: a move the student tries at a stop of their own game goes to coach memory
(coaching_topics) through answer_memory.record_answer, under the idea the
stored move missed. A stop tells the student something is there, so a Watch
answer is right_with_help or wrong, never right_alone.

Step 6b (Mohit: "Ensure the recorded assistance level reflects what the
student actually received"): each event keeps the help the stop gave before
the move: stop_cued (only the stop and its question), idea_named ("A known
trap"), hint ("Why not take?" names a move), answer (a retry after the lines).

F2: the closing card offers one theme drill link per idea the student's own
stops proved, and none when they proved none.
"""
import asyncio
from types import SimpleNamespace

import pytest

from services import answer_memory as am
from tests.test_coaching_relationship_read import UID, _DB

FEN = "r1bqr1k1/ppp2ppp/2nb1n2/3Np3/2PP4/P2BPN2/1P1B1PPP/R2Q1RK1 b - - 0 10"
QUIET = "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1"


def _db(motif="fork", fen=FEN, game="g1"):
    db = _DB()
    db.move_observations.docs.append({
        "user_id": UID, "game_id": game, "move_number": 10, "fen_before": fen,
        "tactic_tags": [{"kind": "missed", "motif": motif}, {"kind": "allowed", "motif": "pin"}],
    })
    db.move_observations.docs.append({
        "user_id": UID, "game_id": game, "move_number": 1, "fen_before": QUIET, "tactic_tags": [],
    })
    return db


def _events(db, topic):
    doc = next((d for d in db.coaching_topics.docs if d["topic_key"] == topic), None)
    return (doc or {}).get("events") or []


def _run(coro):
    return asyncio.run(coro)


def test_stop_cued_is_help():
    assert am.HELP_STOP_CUED == "stop_cued"
    assert am.HELP_STOP_CUED in am.HELP_GIVEN
    assert am.evidence_level(True, am.HELP_STOP_CUED) == am.RIGHT_WITH_HELP
    assert am.evidence_level(False, am.HELP_STOP_CUED) == am.WRONG


def test_a_right_move_at_a_stop_is_kept_as_helped():
    db = _db()
    # The stop's FEN may carry other move counters than the stored analysis.
    stop_fen = FEN.rsplit(" ", 2)[0] + " 3 12"
    out = _run(am.watch_answered(db, UID, "g1", 19, stop_fen, "best"))
    assert list(out) == ["lesson:theme:fork"]
    evs = _events(db, "lesson:theme:fork")
    assert evs and {e.get("surface") for e in evs} == {am.WATCH_SURFACE}
    assert {e.get("answer") for e in evs} == {am.RIGHT_WITH_HELP}
    assert all(e.get("assisted") is True for e in evs)
    assert all((e.get("ref") or {}) == {"kind": "game_move", "id": "g1:19"} for e in evs)
    assert not _events(db, "lesson:theme:pin")       # only a MISSED tag files the answer


def test_a_wrong_move_at_a_stop_is_kept_as_wrong():
    db = _db()
    _run(am.watch_answered(db, UID, "g1", 19, FEN, "mistake"))
    assert {e.get("answer") for e in _events(db, "lesson:theme:fork")} == {am.WRONG}


def _helps(db):
    return [e.get("help") for e in _events(db, "lesson:theme:fork")]


def test_a_stop_that_names_no_idea_keeps_stop_cued():
    for kinds in ((), ["played_vs_stronger"], ["opening"]):
        db = _db()
        _run(am.watch_answered(db, UID, "g1", 19, FEN, "best", kinds=kinds))
        assert set(_helps(db)) == {"stop_cued"}, kinds


def test_each_stop_keeps_the_help_it_showed():
    for kinds, level in ((["known_trap"], "idea_named"), (["looks_free"], "hint"),
                         (["known_trap", "looks_free"], "hint")):
        db = _db()
        _run(am.watch_answered(db, UID, "g1", 19, FEN, "good", kinds=kinds))
        assert set(_helps(db)) == {level}, kinds
        assert {e.get("answer") for e in _events(db, "lesson:theme:fork")} == {am.RIGHT_WITH_HELP}


def test_the_page_can_say_it_showed_more_but_never_less():
    db = _db()
    _run(am.watch_answered(db, UID, "g1", 19, FEN, "best", kinds=(), shown="idea_named"))
    assert set(_helps(db)) == {"idea_named"}
    db = _db()
    _run(am.watch_answered(db, UID, "g1", 19, FEN, "best", kinds=["looks_free"], shown="stop_cued"))
    assert set(_helps(db)) == {"hint"}
    db = _db()
    _run(am.watch_answered(db, UID, "g1", 19, FEN, "best", kinds=(), shown="none"))
    assert set(_helps(db)) == {"stop_cued"}                # "none" is never a Watch level


def test_a_retry_at_the_same_stop_keeps_answer():
    db = _db()
    _run(am.watch_answered(db, UID, "g1", 19, FEN, "mistake"))
    _run(am.watch_answered(db, UID, "g1", 19, FEN, "best"))
    evs = _events(db, "lesson:theme:fork")
    assert [(e["type"], e.get("help"), e.get("answer")) for e in evs] == [
        ("introduced", "stop_cued", am.WRONG),
        ("practised_with_help", "stop_cued", am.WRONG),
        ("practised_with_help", "answer", am.RIGHT_WITH_HELP),
    ]
    # A reload of the same retry writes nothing more.
    _run(am.watch_answered(db, UID, "g1", 19, FEN, "best"))
    assert len(_events(db, "lesson:theme:fork")) == 3


def test_a_second_try_after_the_coachs_hint_keeps_hint_not_answer():
    """Step 7: a wrong try gets a hint and one more try in the same visit."""
    db = _db()
    _run(am.watch_answered(db, UID, "g1", 19, FEN, "mistake"))
    _run(am.watch_answered(db, UID, "g1", 19, FEN, "best", shown="hint", hinted_retry=True))
    evs = _events(db, "lesson:theme:fork")
    assert (evs[-1].get("help"), evs[-1].get("answer")) == ("hint", am.RIGHT_WITH_HELP)
    # Another hinted try later is not a new answer: nothing more is written.
    _run(am.watch_answered(db, UID, "g1", 19, FEN, "mistake", shown="hint", hinted_retry=True))
    assert len(_events(db, "lesson:theme:fork")) == len(evs)
    assert am.watch_help((), "hint", retry=True, hinted_retry=False) == "answer"


def test_a_retry_is_never_a_new_first_answer():
    db = _db()
    _run(am.watch_answered(db, UID, "g1", 19, FEN, "mistake"))
    _run(am.watch_answered(db, UID, "g1", 19, FEN, "best"))
    doc = next(d for d in db.coaching_topics.docs if d["topic_key"] == "lesson:theme:fork")
    assert [a["puzzle_id"] for a in am.earlier_answers(doc, am.WATCH_SURFACE)] == ["g1:19"]


def test_watch_answers_never_prove_an_idea_known():
    db = _DB()
    for i in range(6):
        db.move_observations.docs.append({
            "user_id": UID, "game_id": f"g{i}", "move_number": 10, "fen_before": f"{FEN[:-4]}{i} 10",
            "tactic_tags": [{"kind": "missed", "motif": "fork"}]})
    for i in range(6):
        _run(am.watch_answered(db, UID, f"g{i}", 19, f"{FEN[:-4]}{i} 10", "best"))
    types_ = {e.get("type") for e in _events(db, "lesson:theme:fork")}
    assert "shown_independently" not in types_ and "recalled" not in types_


def test_a_stop_with_no_proved_idea_keeps_nothing():
    db = _db()
    assert _run(am.watch_answered(db, UID, "g1", 1, QUIET, "best")) == {}
    assert db.coaching_topics.docs == []


def test_a_model_game_stop_keeps_nothing():
    db = _db(game="model:abc")
    assert _run(am.watch_answered(db, UID, "model:abc", 19, FEN, "best")) == {}


def test_follow_ups_only_for_ideas_the_stops_proved():
    db = _db()
    stops = [
        {"is_user": True, "fen": FEN},       # missed a fork
        {"is_user": True, "fen": QUIET},     # missed nothing
        {"is_user": False, "fen": FEN},      # the opponent's stop: not his idea
    ]
    links = _run(am.watch_follow_ups(db, UID, "g1", stops))
    assert [l["idea"] for l in links] == ["fork"]
    assert links[0]["url"] == "/training/theme/theme-fork?count=1"
    assert links[0]["title"]
    assert _run(am.watch_follow_ups(db, UID, "g1", [{"is_user": True, "fen": QUIET}])) == []


# ---- the route: one /try writes one coaching_topics event, as stop_cued -------------------

def _route_db():
    db = _db()
    db.watch_sessions.docs.append({"game_id": "g1", "stops": [
        {"ply": 19, "status": "passed", "fen": FEN, "is_user": True, "lines": {}, "kinds": []},
        {"ply": 21, "status": "passed", "fen": FEN, "is_user": True, "lines": {}, "kinds": ["known_trap"]},
        {"ply": 20, "status": "passed", "fen": FEN, "is_user": False, "lines": {}},
    ]})
    return db


@pytest.fixture
def route(monkeypatch):
    import routes.coach_watch as cw
    db = _route_db()
    monkeypatch.setattr(cw, "db", db)

    async def owned(game_id, user):
        return {"game_id": game_id, "user_id": UID}

    monkeypatch.setattr(cw, "_owned_game", owned)
    monkeypatch.setattr(cw, "_judge_try_sync", lambda *a: {"san": "Nxd5", "tier": "best", "say": "x"})
    import services.watch_session.view as view
    monkeypatch.setattr(view, "public_stop", lambda stop: {"lines": {}})
    return cw, db


def test_try_writes_one_stop_cued_event(route):
    cw, db = route
    out = _run(cw.try_move("g1", cw.TryMove(ply=19, san="Nxd5"), SimpleNamespace(user_id=UID)))
    assert out["tier"] == "best"                       # the page's answer is unchanged
    evs = _events(db, "lesson:theme:fork")
    answers = [e for e in evs if e.get("answer")]
    assert answers and {e["answer"] for e in answers} == {am.RIGHT_WITH_HELP}
    assert {(e.get("ref") or {}).get("id") for e in answers} == {"g1:19"}
    assert {e.get("help") for e in answers} == {"stop_cued"}


def test_try_keeps_the_help_from_the_stop_and_the_page(route):
    cw, db = route
    _run(cw.try_move("g1", cw.TryMove(ply=21, san="Nxd5"), SimpleNamespace(user_id=UID)))
    assert {e.get("help") for e in _events(db, "lesson:theme:fork")} == {"idea_named"}
    db.coaching_topics.docs.clear()
    _run(cw.try_move("g1", cw.TryMove(ply=19, san="Nxd5", help="hint"), SimpleNamespace(user_id=UID)))
    assert {e.get("help") for e in _events(db, "lesson:theme:fork")} == {"hint"}


def test_try_at_the_opponents_stop_or_by_another_viewer_keeps_nothing(route):
    cw, db = route
    _run(cw.try_move("g1", cw.TryMove(ply=20, san="Nxd5"), SimpleNamespace(user_id=UID)))
    _run(cw.try_move("g1", cw.TryMove(ply=19, san="Nxd5"), SimpleNamespace(user_id="admin_viewing")))
    assert db.coaching_topics.docs == []


def test_every_surface_now_keeps_its_help_code_and_still_one_event_per_item():
    db = _DB()
    for help_state in ("none", "hint"):
        _run(am.record_answer(db, UID, "lesson:theme:fork", item_id="p1", correct=True,
                              help_state=help_state, surface="game_review_find", ref_kind="solve_attempt"))
    evs = _events(db, "lesson:theme:fork")
    assert [e.get("help") for e in evs] == ["none", "none"]     # introduced + its step; the retry is dropped
    _run(am.record_answer(db, UID, "lesson:theme:pin", item_id="p2", correct=True,
                          help_state="unknown_thing", surface="game_review_find", ref_kind="solve_attempt"))
    assert all("help" not in e for e in _events(db, "lesson:theme:pin"))


# ---- "Show me" before any try (coordinator ruling, Step 6b) ------------------------------

def test_show_me_keeps_that_the_line_was_shown_with_no_answer():
    db = _db()
    assert _run(am.watch_line_shown(db, UID, "g1", 19, FEN)) == {"lesson:theme:fork": True}
    evs = _events(db, "lesson:theme:fork")
    assert [(e["type"], e.get("answer"), e["ref"]["id"]) for e in evs] == [("line_shown", None, "g1:19")]
    doc = next(d for d in db.coaching_topics.docs if d["topic_key"] == "lesson:theme:fork")
    assert am.earlier_answers(doc, am.WATCH_SURFACE) == []          # not an answer
    assert _run(am.watch_line_shown(db, UID, "g1", 19, FEN)) == {"lesson:theme:fork": False}  # reload


def test_a_first_try_after_show_me_keeps_answer():
    db = _db()
    _run(am.watch_line_shown(db, UID, "g1", 19, FEN))
    _run(am.watch_answered(db, UID, "g1", 19, FEN, "best"))
    answers = [e for e in _events(db, "lesson:theme:fork") if e.get("answer")]
    assert answers and {e.get("help") for e in answers} == {"answer"}
    # Another stop of the same game is not touched by it.
    db.move_observations.docs.append({"user_id": UID, "game_id": "g1", "move_number": 12,
                                      "fen_before": FEN[:-4] + "0 12",
                                      "tactic_tags": [{"kind": "missed", "motif": "fork"}]})
    _run(am.watch_answered(db, UID, "g1", 23, FEN[:-4] + "0 12", "best"))
    other = [e for e in _events(db, "lesson:theme:fork") if (e.get("ref") or {}).get("id") == "g1:23"]
    assert other and {e.get("help") for e in other} == {"stop_cued"}


def test_show_me_never_moves_the_topics_state():
    from services import coaching_relationship as cr
    db = _db()
    _run(cr.record(db, UID, "lesson:theme:fork", "resolved", "watch"))
    _run(am.watch_line_shown(db, UID, "g1", 19, FEN))
    doc = next(d for d in db.coaching_topics.docs if d["topic_key"] == "lesson:theme:fork")
    assert cr.state_of(doc["events"]) == "resolved"
    assert "line_shown" not in cr.STATE_EVENTS and "line_shown" not in cr.CLIENT_EVENTS


def test_the_show_me_route_keeps_only_the_students_own_stop(route):
    cw, db = route
    out = _run(cw.line_shown("g1", cw.LineShown(ply=19), SimpleNamespace(user_id=UID)))
    assert out == {"kept": True}
    assert [e["type"] for e in _events(db, "lesson:theme:fork")] == ["line_shown"]
    db.coaching_topics.docs.clear()
    assert _run(cw.line_shown("g1", cw.LineShown(ply=20), SimpleNamespace(user_id=UID))) == {"kept": False}
    assert _run(cw.line_shown("g1", cw.LineShown(ply=19), SimpleNamespace(user_id="admin_viewing"))) == {"kept": False}
    assert _run(cw.line_shown("model:x", cw.LineShown(ply=19), SimpleNamespace(user_id=UID))) == {"kept": False}
    assert db.coaching_topics.docs == []


def test_the_post_the_page_opens_with_carries_the_follow_ups_too(route, monkeypatch):
    # Found on the local stack, 16 Dec: WatchOverlay opens a session with the POST, and
    # only the GET carried follow_up, so the closing card never showed "Try one like it".
    cw, db = route

    async def ready(game_id):
        return {"state": "ready", "session": {"stops": [{"is_user": True, "fen": FEN}]}}

    monkeypatch.setattr(cw, "_state", ready)
    for call in (cw.request_watch, cw.get_watch):
        out = _run(call("g1", SimpleNamespace(user_id=UID)))
        assert [f["idea"] for f in out["follow_up"]] == ["fork"], call.__name__
