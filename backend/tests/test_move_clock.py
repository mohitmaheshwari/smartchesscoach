"""A student is short of time when the clock was low BEFORE the move.

The stored clock is the one after it. Reading it as the time left to think
called a two-minute think "rushed" whenever it ended with the clock nearly gone.
"""
import pytest

from cognitive_gap_service import analyze_cognitive_gap
from services import player_coach_file as pcf
from services.move_clock import (
    clock_before,
    low_clock_expression,
    row_clock_before,
    was_short_of_time,
)
from time_analysis_service import extract_time_data_from_pgn, get_time_context_for_move


# --- the one helper ---------------------------------------------------------

@pytest.mark.parametrize("left,spent,inc,expected", [
    (8, 112, 0, 120),          # the long think that ends with 8 seconds left
    (8, 3, 0, 11),             # really short of time
    (12, 5, 2, 15),            # the increment came back after the move
    (0, 0, 0, 0),
    (None, 5, 0, None),
    (8, None, 0, None),        # first move of a game: nothing to add
    (-1, 5, 0, None),
    ("8", 5, 0, None),
    (True, 5, 0, None),
])
def test_clock_before(left, spent, inc, expected):
    assert clock_before(left, spent, inc) == expected


def test_a_long_think_that_ends_low_is_never_short_of_time():
    row = {"time_left_seconds": 8, "time_spent_seconds": 112}
    assert row_clock_before(row) == 120
    assert was_short_of_time(row) is False


def test_an_unknown_clock_is_never_short_of_time():
    for row in (None, {}, {"time_left_seconds": 8}, {"time_spent_seconds": 1}):
        assert was_short_of_time(row) is False


# --- 1. how often he goes wrong when short of time --------------------------

def _eval(expr, row):
    """Just enough of Mongo's expressions to run the real condition."""
    if isinstance(expr, str) and expr.startswith("$"):
        return row.get(expr[1:])
    if not isinstance(expr, dict):
        return expr
    (op, arg), = expr.items()
    if op == "$ifNull":
        first = _eval(arg[0], row)
        return _eval(arg[1], row) if first is None else first
    vals = [_eval(a, row) for a in arg]
    if op == "$and":
        return all(vals)
    if op == "$add":
        return None if any(v is None for v in vals) else sum(vals)
    # Mongo sorts null below every number; that is the trap being tested.
    a, b = (float("-inf") if v is None else v for v in vals)
    return {"$gte": a >= b, "$lt": a < b}[op]


@pytest.mark.parametrize("left,spent,expected", [
    (8, 112, False),
    (8, 3, True),
    (50, 9, True),
    (50, 10, False),
    (None, 3, False),
    (8, None, False),
    (None, None, False),
])
def test_the_database_condition_agrees(left, spent, expected):
    row = {"time_left_seconds": left, "time_spent_seconds": spent}
    assert _eval(low_clock_expression(60), row) is expected


def test_the_short_clock_rate_counts_good_moves_as_well():
    """It used to count only moves already marked as mistakes, so the answer was
    'always wrong when short of time' for every student."""
    group = next(s["$group"] for s in pcf._decision_pipeline("u") if "$group" in s)
    pressed = group["pressed"]["$sum"]["$cond"][0]
    assert "time_flag" not in str(pressed)
    good = {"time_left_seconds": 8, "time_spent_seconds": 3, "cp_loss": 0,
            "time_flag": None}
    bad = dict(good, cp_loss=300, time_flag="time_pressure_blunder")
    long_think = {"time_left_seconds": 8, "time_spent_seconds": 112,
                  "cp_loss": 300, "time_flag": "time_pressure_blunder"}
    rows = [good, good, good, bad, long_think]
    errors = group["pressed_errors"]["$sum"]["$cond"][0]
    assert sum(_eval(pressed, r) for r in rows) == 4
    assert sum(_eval(errors, r) for r in rows) == 1


def test_a_slow_mistake_with_plenty_of_clock_is_not_a_short_clock():
    group = next(s["$group"] for s in pcf._decision_pipeline("u") if "$group" in s)
    pressed = group["pressed"]["$sum"]["$cond"][0]
    assert _eval(pressed, {"time_left_seconds": 400, "time_spent_seconds": 120,
                           "cp_loss": 300, "time_flag": "slow_paralysis"}) is False


# --- 2. the game-question page ----------------------------------------------

def _pgn(clocks, tc="180"):
    sans = ["e4", "e5", "Nf3", "Nc6", "Bb5", "a6", "Ba4", "Nf6"]
    out, n = [], 0
    for i, clk in enumerate(clocks):
        if i % 2 == 0:
            n += 1
            out.append(f"{n}. {sans[i]} {{[%clk {clk}]}}")
        else:
            out.append(f"{n}... {sans[i]} {{[%clk {clk}]}}")
    # One number per pair: the only shape the PGN reader gets both colours from.
    text = " ".join(out)
    for k in range(1, n + 1):
        text = text.replace(f" {k}... ", " ")
    header = f'[TimeControl "{tc}"]' if tc else '[Event "x"]'
    return f"{header}\n\n{text}"


def test_a_long_think_ending_on_8_seconds_is_not_time_pressure():
    data = extract_time_data_from_pgn(
        _pgn(["0:02:50", "0:02:59", "0:00:08", "0:02:50"]))
    move = get_time_context_for_move(data, 2, "white")
    assert move["clock_after"] == 8 and move["clock_before"] == 170
    assert move["is_time_pressure"] is False
    assert move["time_category"] == "long_think"
    assert "left" not in (move["insight"] or "")


def test_the_move_after_it_really_is_time_pressure_and_shows_the_right_number():
    data = extract_time_data_from_pgn(
        _pgn(["0:02:50", "0:02:59", "0:00:08", "0:02:50", "0:00:05", "0:02:40"]))
    move = get_time_context_for_move(data, 3, "white")
    assert move["time_category"] == "time_pressure"
    assert move["clock_before"] == 8
    assert move["insight"] == "You had only 8s left when you made this move"


def test_no_time_control_does_not_make_the_first_move_a_panic():
    data = extract_time_data_from_pgn(_pgn(["0:00:20", "0:00:20"], tc=None))
    move = get_time_context_for_move(data, 1, "white")
    assert move["clock_before"] is None
    assert move["is_time_pressure"] is False


FEN = "rnbqkbnr/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 2"


def test_the_page_never_calls_the_long_think_rushed():
    data = extract_time_data_from_pgn(
        _pgn(["0:02:50", "0:02:59", "0:00:08", "0:02:50"]))
    move = get_time_context_for_move(data, 2, "white")
    gap = analyze_cognitive_gap(
        fen_before=FEN, user_move_san="Qh5", best_move_san="Nf3",
        eval_before=30, eval_after=-250,
        time_spent_seconds=move["time_spent"],
        clock_remaining_seconds=move["clock_before"])
    assert gap["primary_gap"] != "time_pressure"
    assert "rushed" not in gap["explanation"].lower()


def test_the_page_passes_the_clock_before_the_move():
    import inspect

    from routes import interactive
    source = inspect.getsource(interactive)
    assert 'clock_remaining = tc.get("clock_before")' in source
    assert 'clock_remaining = tc.get("clock_after")' not in source


# --- 3. the tag on a move in game review -------------------------------------

class _Cursor:
    def __init__(self, rows):
        self._rows = list(rows)

    def __aiter__(self):
        return self._gen()

    async def _gen(self):
        for row in self._rows:
            yield row


class _Observations:
    def __init__(self, rows):
        self.rows = rows

    def find(self, query, fields):
        # A field the query forgets to ask for is one the code never sees.
        return _Cursor([{k: v for k, v in r.items() if k in fields}
                        for r in self.rows])


def _tags(**row):
    import asyncio
    from types import SimpleNamespace

    from services.focus_area_badges import get_badges_for_game
    row = {"move_number": 20, "time_flag": "time_pressure_blunder", **row}
    out = asyncio.run(get_badges_for_game(
        SimpleNamespace(move_observations=_Observations([row])), "g", "u"))
    return [b["subtype_key"] for b in out.get(20, [])]


def test_the_tag_stays_when_the_clock_really_was_short():
    assert _tags(time_left_seconds=8, time_spent_seconds=3) == ["time_pressure_blunder"]


def test_a_long_think_ending_on_8_seconds_is_tagged_as_a_long_think():
    assert _tags(time_left_seconds=8, time_spent_seconds=112) == ["slow_paralysis"]


def test_neither_short_nor_long_gets_no_tag():
    assert _tags(time_left_seconds=8, time_spent_seconds=40) == []


def test_an_unknown_clock_gets_no_pressure_tag():
    assert _tags(time_left_seconds=8) == []


def test_the_other_tags_are_left_alone():
    assert _tags(time_flag="slow_paralysis", time_left_seconds=300,
                 time_spent_seconds=95) == ["slow_paralysis"]
    assert _tags(time_flag="snap_decision", time_left_seconds=300,
                 time_spent_seconds=1) == ["snap_decision"]


# --- 4. what the student is told the focus is --------------------------------

def test_the_focus_never_claims_there_was_no_time_to_think():
    """The stored flag covers a long think that used the clock up, so the words
    may say the clock ran low, never that the student was already out of time."""
    from services import focus_recall_stats, focus_why, mission_scoreboard
    from services import primary_weakness_picker as picker
    key = "time_pressure_blunder"
    said = [
        focus_why.WHY_BY_SUBTYPE[key],
        picker._PS_SUBTYPE_PHRASING[key],
        picker._PS_SUBTYPE_PLURAL[key],
        focus_recall_stats._SUBJECT_MAP[key],
        mission_scoreboard._subject_for(key),
    ]
    for text in said:
        for untrue in ("already", "under 30", "pressure", "rush", "no time"):
            assert untrue not in text.lower(), text
