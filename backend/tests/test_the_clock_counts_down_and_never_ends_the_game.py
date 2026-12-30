"""The clock the server keeps for a Play with Coach game.

Two things are locked here. The clock must actually move -- it was frozen for
every game before this -- and it must NEVER end one. Losing on time needs a
rule for games a student walks away from, and until Mohit gives it, a clock
at zero is a clock at zero and the game plays on.
"""
from datetime import datetime, timedelta, timezone

import pytest

from services import coach_clock as cc

NOW = datetime(2026, 12, 30, 12, 0, 0, tzinfo=timezone.utc)


def _ago(seconds: float) -> str:
    return (NOW - timedelta(seconds=seconds)).isoformat()


# --------------------------------------------------------------- time control
@pytest.mark.parametrize("text,base,inc", [
    ("15+10", 900.0, 10.0),
    ("3+2", 180.0, 2.0),
    ("10+0", 600.0, 0.0),
])
def test_the_base_is_minutes_not_seconds(text, base, inc):
    # A coach session says "15+10" for fifteen MINUTES. Reading it as seconds
    # would turn a rapid game into a fifteen-second one.
    assert cc.base_and_increment(text) == (base, inc)


@pytest.mark.parametrize("junk", [None, "", "15", "abc+10", "15+abc", "0+5", "-3+2", 15])
def test_junk_time_control_falls_back_rather_than_crashing(junk):
    assert cc.base_and_increment(junk) == (900.0, 10.0)


def test_the_two_parsers_do_not_share_a_format():
    # services/move_time_fact.py parses the PGN spelling, where the base is in
    # SECONDS. If someone ever points one at the other, this fails loudly.
    from services import move_time_fact

    assert move_time_fact.parse_time_control("600+5")[0] == 600.0
    assert cc.base_and_increment("600+5")[0] == 36000.0


# ------------------------------------------------------------------- stamping
def test_a_session_that_was_never_stamped_is_charged_nothing():
    # Every game in flight when this ships has last_move_at null. Charging it
    # from created_at would bill a week-old game for the whole week.
    after, charged = cc.charge(900.0, None, NOW, 10.0)
    assert after == 900.0
    assert charged is None


def test_an_unstamped_move_does_not_pay_the_increment_either():
    # An increment is payment for a move that was timed. This one was not.
    after, _ = cc.charge(900.0, None, NOW, 10.0)
    assert after == 900.0


def test_elapsed_is_none_not_zero_when_nothing_was_stamped():
    assert cc.elapsed_since(None, NOW) is None
    assert cc.elapsed_since("", NOW) is None
    assert cc.elapsed_since("not-a-date", NOW) is None


def test_a_stored_stamp_is_read_as_a_string_or_a_date():
    assert cc.elapsed_since(_ago(30), NOW) == pytest.approx(30.0)
    assert cc.elapsed_since(NOW - timedelta(seconds=30), NOW) == pytest.approx(30.0)
    naive = (NOW - timedelta(seconds=30)).replace(tzinfo=None)
    assert cc.elapsed_since(naive, NOW) == pytest.approx(30.0)


def test_a_clock_that_disagrees_is_not_a_refund():
    # A stamp in the future means the clocks disagree, not that time ran back.
    assert cc.elapsed_since((NOW + timedelta(seconds=60)).isoformat(), NOW) == 0.0


# ----------------------------------------------------------------- arithmetic
def test_the_thinking_time_comes_off_and_the_increment_goes_on():
    after, charged = cc.charge(900.0, _ago(30), NOW, 10.0)
    assert charged == pytest.approx(30.0)
    assert after == pytest.approx(880.0)


def test_a_fast_move_gains_time_when_there_is_an_increment():
    after, _ = cc.charge(900.0, _ago(2), NOW, 10.0)
    assert after == pytest.approx(908.0)


def test_without_an_increment_a_move_only_costs():
    after, _ = cc.charge(600.0, _ago(5), NOW, 0.0)
    assert after == pytest.approx(595.0)


def test_the_clock_floors_at_zero_and_never_goes_negative():
    after, charged = cc.charge(20.0, _ago(600), NOW, 10.0)
    assert after == 0.0
    assert charged == pytest.approx(600.0)


def test_a_clock_at_zero_stays_at_zero():
    # Without this the increment walks a flagged clock back up every move,
    # which says the opposite of what running out means.
    after, charged = cc.charge(0.0, _ago(2), NOW, 10.0)
    assert after == 0.0
    assert charged is None


def test_a_junk_clock_value_falls_back_to_the_base():
    after, _ = cc.charge("nonsense", _ago(10), NOW, 10.0)
    assert after == pytest.approx(900.0)


# ------------------------------------------------------- which side is charged
def _session(**over):
    doc = {
        "time_control": "15+10",
        "user_time_remaining": 800.0,
        "coach_time_remaining": 850.0,
        "last_move_at": _ago(20),
        "move_history": [],
    }
    doc.update(over)
    return doc


def test_the_students_move_charges_only_the_student():
    fields = cc.clock_fields(_session(), "player", NOW)
    assert fields["user_time_remaining"] == pytest.approx(790.0)
    assert "coach_time_remaining" not in fields


def test_the_coachs_move_charges_only_the_coach():
    # This is the whole point: the coach thinking must not cost the student.
    fields = cc.clock_fields(_session(), "coach", NOW)
    assert fields["coach_time_remaining"] == pytest.approx(840.0)
    assert "user_time_remaining" not in fields


def test_every_move_stamps_the_time():
    for mover in ("player", "coach"):
        assert cc.clock_fields(_session(), mover, NOW)["last_move_at"] == NOW.isoformat()


def test_an_unknown_mover_is_refused_rather_than_guessed():
    for bad in ("user", "student", "white", "", None):
        with pytest.raises(ValueError):
            cc.clock_fields(_session(), bad, NOW)


def test_a_missing_clock_starts_from_the_games_own_base():
    doc = _session(time_control="3+2", user_time_remaining=None)
    fields = cc.clock_fields(doc, "player", NOW)
    assert fields["user_time_remaining"] == pytest.approx(180.0 - 20.0 + 2.0)


def test_what_was_charged_is_recorded_for_a_later_reader():
    fields = cc.clock_fields(_session(), "player", NOW)
    assert fields["user_time_remaining_charged"] == pytest.approx(20.0)


def test_nothing_is_recorded_as_charged_when_nothing_was_measured():
    fields = cc.clock_fields(_session(last_move_at=None), "player", NOW)
    assert "user_time_remaining_charged" not in fields


# ------------------------------------------------------------- what is drawn
def test_the_student_is_ticking_before_anyone_has_moved():
    assert cc.shown_clocks(_session(), NOW)["clock_ticking_for"] == "player"


def test_the_coach_is_ticking_after_the_student_moves():
    doc = _session(move_history=[{"by": "player"}])
    assert cc.shown_clocks(doc, NOW)["clock_ticking_for"] == "coach"


def test_the_student_is_ticking_again_after_the_coach_replies():
    doc = _session(move_history=[{"by": "player"}, {"by": "coach"}])
    assert cc.shown_clocks(doc, NOW)["clock_ticking_for"] == "player"


@pytest.mark.parametrize("over", [
    {"game_over": True},
    {"status": "completed"},
    {"status": "abandoned"},
])
def test_a_finished_game_ticks_for_nobody(over):
    doc = _session(move_history=[{"by": "player"}], **over)
    assert cc.shown_clocks(doc, NOW)["clock_ticking_for"] is None


def test_the_browser_is_given_the_instant_the_numbers_were_true_at():
    shown = cc.shown_clocks(_session(), NOW)
    assert shown["clock_anchored_at"] == _ago(20)
    assert shown["server_now"] == NOW.isoformat()


def test_an_unstamped_session_anchors_to_now_so_nothing_drains_on_load():
    shown = cc.shown_clocks(_session(last_move_at=None), NOW)
    assert shown["clock_anchored_at"] == NOW.isoformat()


def test_both_clocks_are_always_reported():
    shown = cc.shown_clocks(_session(), NOW)
    assert shown["user_time_remaining"] == 800.0
    assert shown["coach_time_remaining"] == 850.0


def test_a_negative_stored_clock_is_shown_as_zero():
    shown = cc.shown_clocks(_session(user_time_remaining=-5.0), NOW)
    assert shown["user_time_remaining"] == 0.0


# ------------------------------------------------------------ the held rule
def test_the_clock_never_ends_the_game():
    """Flag-fall is HELD. Nothing in this module may end anything.

    Read as source so that a future `return {"game_over": True}` or a call to
    an ending helper fails here, where the reason is written down, rather than
    quietly shipping a rule Mohit has not given.
    """
    import inspect

    source = inspect.getsource(cc)
    for forbidden in (
        "game_over\" : True", "game_over\": True", "game_over=True",
        "end_coach_session", "termination_reason", "flag_fall", "timeout",
        "result =", "\"status\": \"completed\"",
    ):
        assert forbidden not in source, (
            f"coach_clock.py contains {forbidden!r}: the clock must never end "
            "a game until the abandonment rule exists."
        )


def test_running_out_of_time_leaves_the_game_running():
    # The whole arrangement, end to end: a student who used every second still
    # gets a session that is not over and a clock that simply reads zero.
    doc = _session(user_time_remaining=5.0, last_move_at=_ago(3600))
    fields = cc.clock_fields(doc, "player", NOW)
    assert fields["user_time_remaining"] == 0.0
    assert "game_over" not in fields
    assert "status" not in fields
    after = {**doc, **fields}
    assert cc.shown_clocks(after, NOW)["clock_ticking_for"] is not None
