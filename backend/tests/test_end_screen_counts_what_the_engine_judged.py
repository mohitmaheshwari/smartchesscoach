"""The end screen may only report what the engine actually judged.

The user tester hung their queen, played on, resigned, and was told
(report_2026-12-14, item 3):

    "No blunders - excellent discipline!", "0 Blunders 0 Mistakes
     0 Inaccuracies", "Accuracy 100%", "Performance Rating 1377 (+177)"

and after resigning a different game on move one: "Accuracy 100%,
Performance Rating 1508, +308 from your 1200".

None of it was measured. services/postgame_analysis.py skipped every
move with no stored eval_before/eval_after, so a game the engine never
judged produced an empty mistake list; the accuracy formula divided
zero centipawns by every move played and returned 100%; and the rating
paid a +100 bonus for an error rate of zero errors nobody had looked
for. It also read the engine's rows by SAN only, and ignored the
`move_quality` and `cp_loss` the live loop writes on every judged move.

One source feeds both end screens, and these tests pin it:
  pwc2/CoachPlay2.jsx -> CoachPlaySidebar -> PostGameLesson
  -> POST /coach/play/analysis -> analyze_postgame.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services.postgame_analysis import (  # noqa: E402
    LEAST_JUDGED_TO_RATE,
    MistakeType,
    _calculate_performance_rating,
    _enough_to_rate,
    _enough_to_score,
    judged_and_played,
)


def history(n, user_color="white", by=True):
    """n half-moves, the student moving first."""
    out = []
    for i in range(n):
        mine = (i % 2 == 0) if user_color == "white" else (i % 2 == 1)
        row = {"move": f"m{i}"}
        if by:
            row["by"] = "player" if mine else "coach"
        out.append(row)
    return out


def judged_rows(indexes, quality="good", cp_loss=10):
    return [{"move_index": i, "move": f"m{i}", "by": "player",
             "move_quality": quality, "cp_loss": cp_loss} for i in indexes]


# ── what counts as judged ────────────────────────────────────────────

def test_a_game_the_engine_never_looked_at_has_nothing_judged():
    judged, played = judged_and_played(history(40), [], "white")
    assert played == 20 and judged == 0
    assert not _enough_to_score(judged, played)
    assert not _enough_to_rate(judged)


def test_one_move_then_resign_is_not_scored():
    judged, played = judged_and_played(history(1), judged_rows([0]), "white")
    assert (judged, played) == (1, 1)
    assert not _enough_to_score(judged, played)
    assert not _enough_to_rate(judged)


def test_a_fully_judged_game_is_scored_and_rated():
    moves = history(40)
    judged, played = judged_and_played(moves, judged_rows(range(0, 40, 2)), "white")
    assert (judged, played) == (20, 20)
    assert _enough_to_score(judged, played) and _enough_to_rate(judged)


def test_half_a_game_judged_is_not_called_the_game():
    moves = history(40)
    judged, played = judged_and_played(moves, judged_rows(range(0, 20, 2)), "white")
    assert (judged, played) == (10, 20)
    assert not _enough_to_score(judged, played)   # the number would describe half


def test_the_student_is_found_by_the_row_and_by_parity():
    """Sessions written before `by` existed still count correctly."""
    with_by = judged_and_played(history(10), judged_rows(range(0, 10, 2)), "white")
    without = judged_and_played(history(10, by=False), judged_rows(range(0, 10, 2)), "white")
    assert with_by == without == (5, 5)
    black = judged_and_played(history(10, "black", by=False),
                              judged_rows(range(1, 10, 2)), "black")
    assert black == (5, 5)


def test_the_engines_own_verdict_is_what_counts():
    """cp_loss and move_quality are what the live loop stores; the end
    screen used to ignore both and look for eval_before/eval_after."""
    moves = history(4)
    rows = [{"move_index": 0, "move": "m0", "move_quality": "blunder", "cp_loss": 900},
            {"move_index": 2, "move": "m2", "move_quality": "good", "cp_loss": 5}]
    judged, played = judged_and_played(moves, rows, "white")
    assert (judged, played) == (2, 2)


def test_a_san_played_twice_does_not_borrow_the_other_moves_verdict():
    moves = [{"move": "Nf3"}, {"move": "e5"}, {"move": "Nf3"}, {"move": "d5"}]
    rows = [{"move_index": 0, "move": "Nf3", "move_quality": "good", "cp_loss": 0},
            {"move_index": 2, "move": "Nf3", "move_quality": "blunder", "cp_loss": 800}]
    judged, played = judged_and_played(moves, rows, "white")
    assert (judged, played) == (2, 2)
    import asyncio

    from services.postgame_analysis import _analyze_mistakes
    found = asyncio.run(_analyze_mistakes(moves, rows, "white"))
    # Exactly one blunder, and it is the second Nf3 -- not two, and not none.
    assert [m.mistake_type for m in found] == [MistakeType.BLUNDER]
    assert found[0].move_number == 2


# ── what the rating may say ──────────────────────────────────────────

def test_no_blunders_is_not_claimed_when_nothing_was_checked():
    rating = _calculate_performance_rating([], history(2), [], 1200, "loss", judged_moves=0)
    assert not any("blunder" in f.lower() for f in rating.key_factors)


def test_no_blunders_names_the_moves_it_checked():
    rating = _calculate_performance_rating(
        [], history(40), [], 1200, "win", judged_moves=LEAST_JUDGED_TO_RATE)
    said = " ".join(rating.key_factors)
    assert f"{LEAST_JUDGED_TO_RATE} moves I checked" in said


def test_an_unjudged_game_no_longer_pays_a_rating_bonus():
    """It used to: error rate zero over a denominator of one gave +100,
    and the tester saw 1200 -> 1508."""
    judged, played = judged_and_played(history(1), [], "white")
    assert not _enough_to_rate(judged)
