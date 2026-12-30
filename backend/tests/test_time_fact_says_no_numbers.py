"""The time fact on a big mistake says a fact, with no number and no label.

SCOPE_STEP2.md section 8 item 3: this test is written before the feature code
it guards, and it is the lock the success criteria name.

What each group here locks, and why it is a test rather than a review note:

  1. No digit reaches a student. Standing rule: compute with numbers, render
     none.
  2. No personality label. The brief bans them, especially for children.
  3. No sentence claims a CAUSE. This one is a FACT check, not a style check.
     Measured on the cohort and refused twice: the cohort is not worse on a low
     clock (error rate 0.119 against 0.127, z = -0.75) and the trace-back does
     not survive its confound (z = -0.65 stage-free). A sentence implying
     either would be a false claim about the student.
  4. The four game-level sentences keep working, unchanged -- the scope
     forbids touching them.
  5. Silence is the default. A move with no clock gets None, never a
     placeholder.
"""
import re

import pytest

from services.clock_note import _LINES as GAME_LINES
from services.move_time_fact import (
    BIG_MISTAKES,
    LONG_TIME,
    MIN_MOVES_FOR_OWN,
    NEARLY_OUT,
    SENTENCES,
    cuts_from,
    fact_for,
    fact_key,
    facts_for_moves,
    family_of,
    percentile,
)

DIGIT = re.compile(r"\d")

#: Number words count too: "two moves left" is a number rendered in letters.
NUMBER_WORDS = (
    "zero", "one", "two", "three", "four", "five", "six", "seven", "eight",
    "nine", "ten", "twenty", "thirty", "sixty", "ninety", "hundred",
    "percent", "per cent", "seconds", "second", "minutes", "minute",
)

#: Words that turn a fact into a label.
LABELS = (
    "impulsive", "impatient", "overconfident", "reckless", "careless", "lazy",
    "panic", "panicky", "nervous", "anxious", "rushed player", "slow player",
    "overthinker", "weak under pressure", "struggles when", "tends to",
    "you always", "you never", "your problem", "too slow", "too fast",
)

#: Phrases that assert a cause this cohort does not support.
CAUSE_WORDS = (
    "because", "that is why", "which is why", "caused", "led to",
    "as a result", "due to", "you wasted", "spent too long", "still chose",
    "that is what went wrong", "no wonder",
)

ALL_SENTENCES = sorted(SENTENCES.items())


# ------------------------------------------------------------ 1. no numbers

@pytest.mark.parametrize("key,line", ALL_SENTENCES)
def test_a_time_fact_never_shows_a_digit(key, line):
    assert not DIGIT.search(line), f"{key} shows a digit: {line!r}"


@pytest.mark.parametrize("key,line", ALL_SENTENCES)
def test_a_time_fact_never_spells_a_number_in_words(key, line):
    low = line.lower()
    for word in NUMBER_WORDS:
        assert word not in low, f"{key} says {word!r}, which is a number: {line!r}"


@pytest.mark.parametrize("key,line", sorted(GAME_LINES.items()))
def test_the_game_level_lines_still_show_no_number(key, line):
    """The scope forbids changing these; this notices if anyone does."""
    assert not DIGIT.search(line), f"{key} shows a digit: {line!r}"


def test_the_four_game_level_sentences_are_untouched():
    assert set(GAME_LINES) == {"middle", "middle_twice", "ending", "ending_twice"}


# -------------------------------------------------- 2 and 3. no label, no cause

@pytest.mark.parametrize("key,line", ALL_SENTENCES)
def test_a_time_fact_never_labels_the_student(key, line):
    low = line.lower()
    for bad in LABELS:
        assert bad not in low, f"{key} labels the student ({bad!r}): {line!r}"


@pytest.mark.parametrize("key,line", ALL_SENTENCES)
def test_a_time_fact_never_claims_a_cause(key, line):
    """The clock is reported, never blamed. Unsupported on this cohort."""
    low = line.lower()
    for bad in CAUSE_WORDS:
        assert bad not in low, f"{key} claims a cause ({bad!r}): {line!r}"


@pytest.mark.parametrize("key,line", ALL_SENTENCES)
def test_a_time_fact_is_one_short_sentence_in_plain_words(key, line):
    assert line.endswith("."), f"{key} is not one finished sentence: {line!r}"
    assert line.count(".") == 1, f"{key} is more than one sentence: {line!r}"
    assert len(line.split()) <= 12, f"{key} is too long to read at a glance: {line!r}"


def test_the_two_sentences_are_the_ones_the_scope_approved():
    """V1 is exactly two. The third was dropped; it must not creep back."""
    assert set(SENTENCES) == {"nearly_out_of_time", "long_time"}
    assert SENTENCES["nearly_out_of_time"] == NEARLY_OUT
    assert SENTENCES["long_time"] == LONG_TIME
    for line in SENTENCES.values():
        assert "at once" not in line.lower()
        assert "plenty of time" not in line.lower()


@pytest.mark.parametrize("key,line", ALL_SENTENCES)
def test_every_sentence_is_about_this_move_not_the_game(key, line):
    low = line.lower()
    assert "this move" in low or "played this" in low, (
        f"{key} does not point at the move it sits on: {line!r}")


# --------------------------------------------------------- 5. silence first

CUTS = {"left_below": 30.0, "spent_above": 25.0, "moves": 400, "own": True}


def test_a_move_with_no_clock_gets_silence_not_a_placeholder():
    assert fact_for("blunder", None, None, CUTS) is None
    assert fact_for("blunder", "", "", CUTS) is None


def test_a_game_with_no_parsed_time_control_gets_silence():
    """No cuts means the time control did not parse. Say nothing."""
    assert fact_for("blunder", 2.0, 90.0, None) is None
    assert fact_for("blunder", 2.0, 90.0, {}) is None


@pytest.mark.parametrize("grade", ["best", "good", "excellent", "inaccuracy", "brilliant", "", None])
def test_only_a_big_mistake_gets_a_time_fact(grade):
    assert fact_for(grade, 2.0, 90.0, CUTS) is None


@pytest.mark.parametrize("grade", sorted(BIG_MISTAKES))
def test_a_big_mistake_low_on_the_clock_gets_the_nearly_out_line(grade):
    got = fact_for(grade, 10.0, 1.0, CUTS)
    assert got == {"key": "nearly_out_of_time", "text": NEARLY_OUT}


def test_a_big_mistake_after_a_long_think_gets_the_long_line():
    got = fact_for("mistake", 400.0, 90.0, CUTS)
    assert got == {"key": "long_time", "text": LONG_TIME}


def test_a_comfortable_move_gets_nothing():
    assert fact_for("blunder", 400.0, 5.0, CUTS) is None


def test_nearly_out_of_time_wins_when_both_conditions_hold():
    """One clock sentence per move, and this is the more concrete one."""
    assert fact_key("blunder", 10.0, 90.0, CUTS) == "nearly_out_of_time"


def test_the_cut_is_exclusive_at_its_own_boundary():
    """Exactly at the cut is normal play, not an extreme."""
    assert fact_key("blunder", 30.0, 1.0, CUTS) is None
    assert fact_key("blunder", 400.0, 25.0, CUTS) is None


# ------------------------------------------- the thresholds, as measured

def test_the_family_rule_matches_the_measured_one():
    """Under ten minutes is blitz; any increment is its own family."""
    assert family_of(600, 0) == "rapid"
    assert family_of(900, 10) == "rapid_inc"
    assert family_of(300, 0) == "blitz"
    assert family_of(180, 2) == "blitz_inc"
    assert family_of(599, 0) == "blitz"


@pytest.mark.parametrize("bad", [None, 0, -5, "", "abc"])
def test_an_unparsed_time_control_has_no_family(bad):
    assert family_of(bad, 0) is None


def test_the_percentile_is_the_nearest_rank_the_run_used():
    """Same arithmetic as step2_coverage.py:35. A different interpolation
    would silently move every shipped cut."""
    vals = list(range(1, 101))        # 1..100
    assert percentile(vals, 10) == 11
    assert percentile(vals, 90) == 90
    assert percentile([], 10) is None
    assert percentile([7.0], 10) == 7.0


def test_a_student_with_enough_moves_gets_their_own_cut():
    left = list(range(MIN_MOVES_FOR_OWN))
    spent = list(range(MIN_MOVES_FOR_OWN))
    cuts = cuts_from(left, spent)
    assert cuts["own"] is True
    assert cuts["moves"] == MIN_MOVES_FOR_OWN


def test_a_student_with_too_few_moves_is_marked_for_the_fallback():
    cuts = cuts_from(list(range(50)), list(range(50)))
    assert cuts["own"] is False, "a thin sample must not pass as the student's own cut"


def test_no_moves_at_all_gives_no_cuts():
    assert cuts_from([], []) is None


def test_junk_clock_values_are_ignored_rather_than_counted():
    cuts = cuts_from([None, "x", -1, 10, 20, 30], [None, "x", -1, 1, 2, 3])
    assert cuts["moves"] == 3


# ----------------------------------------------------- attaching to moves

def test_facts_come_back_in_move_order_with_their_move_number():
    rows = [
        {"move_number": 33, "execution_quality": "blunder",
         "time_left_seconds": 9, "time_spent_seconds": 1},
        {"move_number": 12, "execution_quality": "mistake",
         "time_left_seconds": 400, "time_spent_seconds": 90},
        {"move_number": 20, "execution_quality": "best",
         "time_left_seconds": 9, "time_spent_seconds": 1},
    ]
    got = facts_for_moves(rows, CUTS)
    assert [r["move_number"] for r in got] == [12, 33]
    assert got[0]["text"] == LONG_TIME
    assert got[1]["text"] == NEARLY_OUT


def test_a_row_with_no_move_number_is_dropped_not_guessed():
    """These attach by move number; a wrong number puts the sentence on
    someone else's move."""
    rows = [{"execution_quality": "blunder", "time_left_seconds": 1,
             "time_spent_seconds": 1}]
    assert facts_for_moves(rows, CUTS) == []


def test_no_moves_and_no_cuts_both_give_an_empty_list_not_an_error():
    assert facts_for_moves([], CUTS) == []
    assert facts_for_moves(None, CUTS) == []
    assert facts_for_moves([{"move_number": 1, "execution_quality": "blunder",
                             "time_left_seconds": 1, "time_spent_seconds": 1}], None) == []
