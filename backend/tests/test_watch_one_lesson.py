"""One mistake, one stop.

Mohit, 2026-12-23: "you're explaining one mistake in multiple stops ... when user makes a
mistake, you show the mistake and best move and all that and then the opponent didn't do that
and then at opponent's turn if they missed it, you again show the same thing, this is terrible".

A mistake the other side did not punish was shown twice: at the mistake, with the punishment
that was there, and at the other side's next move, with that same punishment as its better
move. Now the pair is one stop, the student's own.

Stops are hand-built; no game of a real student is used.
Run: python -m pytest backend/tests/test_watch_one_lesson.py
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from services.watch_session import picker  # noqa: E402


def _stop(ply, is_user, played_line, better, kind="played_vs_stronger"):
    return {"ply": ply, "is_user": is_user, "kinds": [kind], "move_number": ply // 2 + 1,
            "branches": [{"label": "played", "san": played_line[0], "line_san": list(played_line)},
                         {"label": "stronger", "san": better, "line_san": [better]}]}


def test_the_students_unpunished_mistake_is_one_stop_not_two():
    # 20.Qc2? could be met by Bxc2; the opponent played Rxa3, and Watch also stopped there
    # with Bxc2 as the better move. Only the student's stop stays.
    mine = _stop(38, True, ["Qc2", "Bxc2", "Rxc2"], "Qc6")
    theirs = _stop(39, False, ["Rxa3", "Qb2"], "Bxc2")
    kept, folded = picker.one_lesson([theirs, mine])
    assert kept == [mine] and folded == [theirs]


def test_the_opponents_mistake_the_student_missed_keeps_the_students_stop():
    theirs = _stop(40, False, ["Nf4", "Bxf4"], "Bc1")
    mine = _stop(41, True, ["Kh8", "Qd2"], "Bxf4")
    kept, folded = picker.one_lesson([theirs, mine])
    assert kept == [mine] and folded == [theirs]


def test_a_different_better_move_is_a_different_lesson():
    mine = _stop(38, True, ["Qc2", "Bxc2"], "Qc6")
    theirs = _stop(39, False, ["Rxa3", "Qb2"], "Nd6")
    kept, folded = picker.one_lesson([mine, theirs])
    assert kept == [mine, theirs] and folded == []


def test_stops_not_next_to_each_other_both_stay():
    mine = _stop(38, True, ["Qc2", "Bxc2"], "Qc6")
    theirs = _stop(41, False, ["Rxa3", "Qb2"], "Bxc2")
    kept, _ = picker.one_lesson([mine, theirs])
    assert kept == [mine, theirs]


def test_a_good_move_stop_is_never_folded():
    mine = _stop(38, True, ["Nd5", "exd5"], "Nf3", kind="good_find")
    theirs = _stop(39, False, ["exd5", "Qxd5"], "exd5")
    kept, _ = picker.one_lesson([mine, theirs])
    assert kept == [mine, theirs]


def test_a_chain_folds_each_pair_once():
    # Student errs, opponent misses it, student errs again, opponent misses that too.
    a = _stop(30, True, ["Qc2", "Bxc2"], "Qc6")
    b = _stop(31, False, ["Rxa3", "Qb2"], "Bxc2")
    c = _stop(32, True, ["Rb1", "Bxb1"], "Qb2")
    d = _stop(33, False, ["Ra8", "Bc6"], "Bxb1")
    kept, folded = picker.one_lesson([a, b, c, d])
    assert kept == [a, c] and folded == [b, d]


def test_pick_stops_lists_the_folded_stop_with_its_reason(monkeypatch):
    mine = _stop(38, True, ["Qc2", "Bxc2", "Rxc2"], "Qc6")
    theirs = _stop(39, False, ["Rxa3", "Qb2"], "Bxc2")
    monkeypatch.setattr(picker, "_candidates", lambda rows: [{"ply": 38}, {"ply": 39}])
    monkeypatch.setattr(picker, "_judge", lambda eng, r, game, took: ("stop", mine if r["ply"] == 38 else theirs))
    monkeypatch.setattr(picker, "teach_once", lambda stops, memory=None: (stops, []))   # topics need real lines
    stops, dropped = picker.pick_stops([], [], None)
    assert [s["ply"] for s in stops] == [38]
    assert {"ply": 39, "why": "the same lesson as the stop next to it: told once there"}.items() <= dropped[0].items()
