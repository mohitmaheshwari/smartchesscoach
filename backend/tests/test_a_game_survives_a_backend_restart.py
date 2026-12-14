"""
A game in progress survives a deploy.

report_2026-12-14: "In 2 of the 4 games the coach never answered my move. The
board said 'Your turn', the panel went empty, and every later move was
ignored." Both games overlapped a release.

The coach's reply runs in asyncio.create_task(_process_move_and_respond(...))
(routes/coach_play.py:9214, :9228). A restart kills that task; nothing ever
re-queued it, so the session kept coach_move_pending: True forever and the
client polled a turn that would never resolve.

services/coach_turn_recovery decides, from the stored session alone, whether
the coach still owes the game a move. routes/coach_play._resume_the_coachs_
turn_if_owed re-queues exactly the task that was lost, from the two endpoints
a waiting client hits: GET /state/{id} and GET /move-feedback/{id}.

Run directly:
    python -m pytest tests/test_a_game_survives_a_backend_restart.py
"""

import os
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from services.coach_turn_recovery import (  # noqa: E402
    RESUME_AFTER_S,
    clear_resuming,
    coach_owes_a_move,
    mark_resuming,
    resume_arguments,
    resume_is_due,
    seconds_since_last_move,
)

# The student (White) has just played e4; the coach owes a reply.
AFTER_E4 = "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1"
START = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"


def _session(**over):
    ago = datetime.now(timezone.utc) - timedelta(seconds=RESUME_AFTER_S + 30)
    doc = {
        "session_id": "sess-1",
        "status": "active",
        "user_color": "white",
        "user_rating": 1200,
        "action_revision": 7,
        "coach_move_pending": True,
        "current_fen": AFTER_E4,
        "move_history": [{
            "move": "e4", "by": "player",
            "fen_before": START, "fen_after": AFTER_E4,
            "timestamp": ago.isoformat(),
        }],
    }
    doc.update(over)
    return doc


def setup_function(_fn):
    clear_resuming("sess-1")


# ─── does the coach owe a move? ─────────────────────────────────────

def test_a_frozen_game_is_recognised():
    assert coach_owes_a_move(_session())


def test_a_game_with_no_pending_flag_owes_nothing():
    assert coach_owes_a_move(_session(coach_move_pending=False)) is None


def test_a_finished_game_is_not_resumed():
    assert coach_owes_a_move(_session(status="completed")) is not None  # reason given
    assert not resume_is_due(_session(status="completed"))


def test_a_stale_flag_on_the_students_turn_is_not_a_pending_turn():
    """
    The flag alone is not the question. Here the stored position says the
    STUDENT is to move, so there is no coach reply to recompute.
    """
    doc = _session(current_fen=START)
    doc["move_history"].append({
        "move": "e5", "by": "coach",
        "fen_before": AFTER_E4, "fen_after": START,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    })
    assert coach_owes_a_move(doc) is None


def test_a_mated_position_is_not_resumed():
    mate = "rnb1kbnr/pppp1ppp/8/4p3/6Pq/5P2/PPPPP2P/RNBQKBNR w KQkq - 1 3"
    assert coach_owes_a_move(_session(current_fen=mate)) is None


def test_a_black_students_game_reads_the_other_way_round():
    doc = _session(user_color="black", current_fen=START)
    doc["move_history"] = [{
        "move": "e5", "by": "player",
        "fen_before": AFTER_E4, "fen_after": START,
        "timestamp": (datetime.now(timezone.utc)
                      - timedelta(seconds=RESUME_AFTER_S + 30)).isoformat(),
    }]
    assert coach_owes_a_move(doc)


def test_an_unparsable_position_is_left_alone():
    assert coach_owes_a_move(_session(current_fen="not a fen")) is None


# ─── when is a resume due? ──────────────────────────────────────────

def test_a_reply_still_in_flight_is_not_duplicated():
    fresh = _session()
    fresh["move_history"][-1]["timestamp"] = datetime.now(timezone.utc).isoformat()
    assert coach_owes_a_move(fresh)
    assert not resume_is_due(fresh), "a task queued a second ago is probably alive"


def test_a_long_wait_is_due():
    assert resume_is_due(_session())


def test_a_session_already_being_resumed_is_not_queued_twice():
    mark_resuming("sess-1")
    try:
        assert not resume_is_due(_session())
    finally:
        clear_resuming("sess-1")


def test_the_wait_is_measured_from_the_last_move():
    waited = seconds_since_last_move(_session())
    assert waited is not None and waited >= RESUME_AFTER_S


def test_a_history_with_no_timestamp_still_resumes():
    doc = _session()
    doc["move_history"][-1].pop("timestamp")
    assert resume_is_due(doc), "no clock to wait on means nothing is in flight"


# ─── the arguments the lost task carried ─────────────────────────────

def test_the_resume_rebuilds_the_lost_call():
    args = resume_arguments(_session())
    assert args == {
        "session_id": "sess-1",
        "user_move": "e4",
        "fen_before": START,
        "fen_after_user": AFTER_E4,
        "user_rating": 1200,
        "user_color": "white",
        "move_number": 1,
        "game_over": False,
        "expected_action_revision": 7,
    }


def test_the_revision_is_the_sessions_current_one():
    """
    The killed task's own expected_action_revision died with it, and
    _process_move_and_respond aborts when the number does not match the
    session. The resume has to carry what is stored now.
    """
    assert resume_arguments(_session(action_revision=42))["expected_action_revision"] == 42


def test_a_session_with_no_history_cannot_be_resumed():
    assert resume_arguments(_session(move_history=[])) is None


def test_a_history_entry_missing_its_position_cannot_be_resumed():
    doc = _session()
    doc["move_history"][-1].pop("fen_before")
    assert resume_arguments(doc) is None


# ─── the route wiring ────────────────────────────────────────────────

def test_the_route_queues_the_task_it_lost(monkeypatch):
    import asyncio

    import routes.coach_play as route

    called = {}

    async def _fake_process(**kwargs):
        called.update(kwargs)

    monkeypatch.setattr(route, "_process_move_and_respond", _fake_process)

    async def _go():
        queued = await route._resume_the_coachs_turn_if_owed(_session())
        # Let the created task run.
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        return queued

    assert asyncio.run(_go()) is True
    assert called.get("user_move") == "e4"
    assert called.get("expected_action_revision") == 7


def test_the_route_does_nothing_for_a_healthy_game(monkeypatch):
    import asyncio

    import routes.coach_play as route

    async def _boom(**_kwargs):
        raise AssertionError("a healthy game must not be resumed")

    monkeypatch.setattr(route, "_process_move_and_respond", _boom)
    healthy = _session(coach_move_pending=False)
    assert asyncio.run(route._resume_the_coachs_turn_if_owed(healthy)) is False


def test_both_waiting_endpoints_call_the_resume():
    """
    The client waits on one of two endpoints. Both have to recover, or the
    surface that polls the other one stays frozen.
    """
    import inspect

    import routes.coach_play as route

    for fn in (route.get_coach_play_state, route.get_coach_play_move_feedback):
        src = inspect.getsource(inspect.unwrap(fn))
        assert "_resume_the_coachs_turn_if_owed" in src, fn.__name__


# ─── AND THE REOPENED GAME NAMES THE COACH'S MOVE ─────────────────
#
# report_2026-12-14, R92/R93 retest, game c29cb389: the reload reopened the
# right position with the coach's reply on the board, but the panel read
# "COACH PLAYED ?" instead of "Be7". Two holes, one on each side.


def _route_source():
    import io
    import os

    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "routes", "coach_play.py")
    return io.open(path, encoding="utf-8").read()


def _coach_play2_source():
    import io
    import os

    path = os.path.join(
        os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
        "frontend", "src", "pwc2", "CoachPlay2.jsx")
    return io.open(path, encoding="utf-8").read()


def test_every_writer_of_the_coachs_last_move_stores_its_san():
    """Three places write last_coach_move. The panel reads `san` before
    `move`; one writer leaving `san` out is a name waiting to go missing."""
    source = _route_source()
    writers = []
    at = 0
    while True:
        at = source.find('"last_coach_move": {', at)
        if at == -1:
            break
        end = source.index("},", at)
        writers.append(source[at:end])
        at = end
    assert len(writers) >= 3, f"expected every writer to be found, got {len(writers)}"
    for block in writers:
        assert '"san"' in block, block


def test_a_reopened_game_restores_the_name_of_the_coachs_move():
    """setLastCoachMoveSan is called by the poll that arrives with the
    coach's reply. A reload never goes through that poll, so resumeSession
    has to restore it too -- or the panel renders its "?" fallback."""
    source = _coach_play2_source()
    at = source.index("const resumeSession = async (sessionId")
    body = source[at:source.index("resumeSessionRef.current = resumeSession", at)]
    assert "setLastCoachMoveSan(" in body, (
        "resumeSession must name the coach's move, like the poll does"
    )
    assert "last_coach_move" in body


def test_the_panel_still_has_a_fallback_rather_than_a_blank():
    """Belt and braces: if the name is ever missing again the student sees
    a "?", not an empty line that reads like the coach said nothing."""
    import io
    import os

    path = os.path.join(
        os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
        "frontend", "src", "components", "coach", "CoachPlaySidebar.jsx")
    assert 'lastCoachMoveSan || "?"' in io.open(path, encoding="utf-8").read()
