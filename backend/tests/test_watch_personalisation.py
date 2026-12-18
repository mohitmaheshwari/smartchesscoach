"""Watch with coach, read for THIS student (2026-12-09).

Watch used to read nothing about the player it was talking to. The facts packet
now carries one small "student" section -- the difficulty his file is tracking
and the rule written for it -- so the words can put that idea first when a stop
shows it. These tests hold the two things that make the change safe:

  * with no student, every byte the writer and the checker see is what they saw
    before (the flag is live for real people, so the default must not move);
  * the section can never be the reason a stop is held: it carries no number and
    no move-shaped token, it is given to the CHECKER as well as the writer, and
    the prompt forbids turning the student's history into a claim about this
    position.

No engine, no Maia, no model call: `ask` is a stub that records what it was given.
"""
import json

from services.watch_session.writer import (CHECKER_SCHEMA, SCHEMA, STUDENT_MAX, SYSTEM, code_checks, packet,
                                           student_facts, write_stop, writer_system)

FEN = "r1bqkbnr/pppp1ppp/2n5/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq - 2 3"

# A real pair: the label is services.coach_plan_service.PROBLEMS' own wording for
# gap:piece_safety:destination_safety_exact, the rule is RULES["landing"][0].
LABEL = "Leaving a piece where it can be taken"
RULE = "Do the three looks before every move that puts a piece on a new square."
STUDENT = {"habit": {"label": LABEL, "rule": RULE, "pattern": None, "kind": "landing",
                     "practice_key": "piece_safety", "times": 6, "in_games": 4, "of_games": 30,
                     "examples": 2, "example": {"san": "Nd5", "fen": FEN}, "since": "2026-11-20"},
           "plays": [{"side": "white", "line": "e4 Nf3", "his_move": "Bc4", "better": "d4"}]}


def _line(label, san, moves, cp_end, **kw):
    base = {"label": label, "uci": "", "san": san, "line_san": moves, "events": [], "mover_lost": [],
            "other_lost": [], "ends_in_mate": False, "material_for_mover": 0, "cp_at_end_for_mover": cp_end,
            "happened": label == "played"}
    base.update(kw)
    return base


def _stop(is_user=True, played_cp=-300, stronger_cp=40):
    return {"ply": 4, "move_number": 3, "fen": FEN, "mover": "white", "is_user": is_user,
            "kinds": ["played_vs_stronger"], "weight": 300, "levels": [1300, 1700], "best_san": "Bc4",
            "branches": [_line("played", "Nc3", ["Nc3", "Nf6"], played_cp),
                         _line("stronger", "Bc4", ["Bc4", "Bc5"], stronger_cp)],
            "trap": None}


def _ans(*beats, remember="Look at Bc4 first."):
    return {"beats": [{"say": s, "board": b, "upto": u} for s, b, u in beats], "remember": remember}


# --------------------------------------------------------------------------
# 1. nothing changes when there is no student
# --------------------------------------------------------------------------
def test_packet_with_no_student_is_exactly_the_old_packet():
    stop = _stop()
    assert packet(stop, student=None) == packet(stop)
    assert "student" not in packet(stop)


def test_an_empty_or_habitless_student_changes_nothing():
    stop = _stop()
    for empty in ({}, {"habit": None}, {"habit": {}}, {"plays": [{"side": "white", "line": "e4"}]},
                  {"habit": {"rule": RULE}}):          # a rule with no label is not a difficulty
        assert packet(stop, student=empty) == packet(stop)
        assert student_facts(empty) is None
    assert student_facts(None) is None


def test_write_stop_without_a_student_sends_the_old_prompts():
    stop = _stop()
    seen = []

    def ask(system, text, schema, model):
        seen.append((system, text))
        return ({"problems": []} if schema is CHECKER_SCHEMA
                else _ans(("What would you play here?", "position", 0))), 0.0

    out = write_stop(stop, "white", ask, model="gpt-6-luna")
    assert out["packet"] == packet(stop)
    assert all("student" not in text for _, text in seen)


# --------------------------------------------------------------------------
# 2. the student's working-on reaches the facts
# --------------------------------------------------------------------------
def test_the_packet_says_what_the_student_is_working_on():
    p = packet(_stop(), student=STUDENT)
    assert LABEL in p["student"].values()
    assert RULE in p["student"].values()
    # Its own named section, and nothing else in the packet moved.
    assert {k: v for k, v in p.items() if k != "student"} == packet(_stop())


def test_the_student_section_carries_no_counts_and_no_boards():
    # The file holds times / in_games / of_games / example FENs. None of them belong
    # here: a number in a beat fails the "number" code check, and published text in
    # this product carries no numbers.
    sf = student_facts(STUDENT)
    blob = json.dumps(sf)
    assert not any(ch.isdigit() for ch in blob), blob
    assert "fen" not in blob.lower() and FEN not in blob
    assert len(sf) == 2


def test_write_stop_gives_the_student_to_the_writer_and_the_checker():
    stop = _stop()
    seen = []

    def ask(system, text, schema, model):
        seen.append((system, text, schema, model))
        return ({"problems": []} if schema is CHECKER_SCHEMA
                else _ans(("What would you play here?", "position", 0))), 0.0

    out = write_stop(stop, "white", ask, model="gpt-6-luna", student=STUDENT)
    assert out["status"] == "passed"
    assert out["packet"]["student"]
    kinds = {}
    for system, text, schema, model in seen:
        kinds["checker" if schema is CHECKER_SCHEMA else "writer"] = text
    assert set(kinds) == {"writer", "checker"}
    # The CHECKER sees the student section too, so a sentence that repeats it is
    # checkable against the facts instead of looking invented to the second model.
    for who, text in kinds.items():
        assert LABEL in text, who
        assert RULE in text, who


# --------------------------------------------------------------------------
# 3. the prompt tells the writer to drop it when the position does not show it
# --------------------------------------------------------------------------
def test_the_prompt_tells_the_writer_to_ignore_the_section_when_it_does_not_fit():
    for system in (SYSTEM, writer_system("gpt-6-luna"), writer_system("claude-sonnet-5-5")):
        assert '"student" section' in system
        assert "ignore the whole section and say nothing about it" in system
        assert "never force the link" in system
        assert "Never put it in beat 1" in system


def test_the_prompt_does_not_licence_the_students_history_as_a_chess_claim():
    system = writer_system("gpt-6-luna")
    assert "it is never a chess claim about this position" in system
    assert "never say the difficulty happened in this game unless a line in these facts shows it" in system
    assert "Never say how often they do it or in how many games" in system
    assert 'never say "you always" or "you often"' in system
    # And the hard rule that outranks all of this is still the first one.
    assert "Use ONLY the facts given." in system
    # The section only decides which idea leads; it is not a new source of chess.
    assert "It tells you which idea to put first" in system


# --------------------------------------------------------------------------
# 4. the section cannot be the reason a stop is held
# --------------------------------------------------------------------------
def test_text_that_would_trip_a_code_check_is_dropped_not_cleaned():
    assert student_facts({"habit": {"label": "Missing forks", "rule": "Look at Nf3 before you move."}}) == {
        "the difficulty this student is working on": "Missing forks"}
    assert student_facts({"habit": {"label": "Missing forks", "rule": "Do 3 looks every move."}}) == {
        "the difficulty this student is working on": "Missing forks"}
    assert student_facts({"habit": {"label": "Missing e4 chances"}}) is None
    assert student_facts({"habit": {"label": "x" * (STUDENT_MAX + 1)}}) is None


def test_the_real_labels_and_rules_survive_the_guard():
    from services import coach_plan_service as cp

    for kind, pattern, label in cp.PROBLEMS.values():
        assert student_facts({"habit": {"label": label}}), label
        for rule in cp.rule_options(kind, pattern):
            sf = student_facts({"habit": {"label": label, "rule": rule["text"]}})
            assert sf and rule["text"] in sf.values(), rule


def _knight_left_stop():
    # Nd4 puts the knight where Nxd4 takes it: a stop that proves "leaving a piece where it can be taken".
    return {"ply": 4, "move_number": 3, "fen": FEN, "mover": "white", "is_user": True,
            "kinds": ["played_vs_stronger"], "weight": 300, "levels": [1300, 1700], "best_san": "Bc4",
            "trap": None,
            "branches": [_line("played", "Nd4", ["Nd4", "Nxd4"], -300, mover_lost=["knight"],
                               material_for_mover=-3, captures=[{"i": 1, "san": "Nxd4", "by": "other",
                                                                 "took": "knight"}]),
                         _line("stronger", "Bc4", ["Bc4", "Bc5"], 40)]}


def test_saying_it_is_the_thing_he_is_working_on_passes_where_the_stop_proves_it():
    # The sentence the new prompt asks for, on a stop that is about that difficulty.
    # If the code checks held this, the feature would quietly hold stops instead.
    stop = _knight_left_stop()
    rem = "Before you move, check which of your pieces they can win: here after Nd4, Nxd4 wins your knight."
    with_student = _ans(("What would you play here?", "position", 0),
                        ("You played Nd4, and Nxd4 took your knight. This is the thing you are working on: "
                         "leaving a piece where it can be taken.", "played", 2), remember=rem)
    assert code_checks(with_student, stop, "white") == []


def test_saying_it_is_the_thing_he_is_working_on_is_held_where_no_habit_is_proved():
    # Nc3 Nf6 loses nothing, so no habit is proved and the sentence is a claim the stop does not back
    # (held-out check 18 Dec, h28: shown to a student). Changed 18 Dec from "passes": the prompt only
    # allows the idea "when a line in the facts shows it", and this line does not.
    stop = _stop()
    plain = _ans(("What would you play here?", "position", 0),
                 ("You played Nc3, and your opponent is better after it.", "played", 2))
    with_student = _ans(("What would you play here?", "position", 0),
                        ("You played Nc3, and your opponent is better after it. This is the thing you are "
                         "working on: leaving a piece where it can be taken.", "played", 2))
    assert code_checks(plain, stop, "white") == []
    assert [p["check"] for p in code_checks(with_student, stop, "white")] == ["habit_claim_not_proved"]


def test_the_schema_is_untouched():
    # No new field for the writer to fill: the student section is input only.
    assert set(SCHEMA["properties"]) == {"beats", "remember"}
    assert set(SCHEMA["properties"]["beats"]["items"]["properties"]) == {"say", "board", "upto"}
